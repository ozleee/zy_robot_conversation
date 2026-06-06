import json
import queue
import threading
import time
from typing import Iterator

import grpc
import numpy as np
import rclpy
from rclpy.node import Node
from std_msgs.msg import Bool, Int16MultiArray, String

from robot_conversation_common.monitor_protocol import (
    build_asr_payload,
    build_monitor_event,
)

from . import vad_asr_pb2
from . import vad_asr_pb2_grpc


class VadAsrNode(Node):
    def __init__(self):
        super().__init__("vad_asr_node")

        self._declare_parameters()
        self._load_parameters()

        self.pub_pcm = self.create_publisher(Int16MultiArray, "/vad/speech_pcm", 10)
        self.pub_evt = self.create_publisher(Bool, "/vad/event", 10)
        self.pub_text = self.create_publisher(String, "/asr/text", 10)
        self.pub_partial = self.create_publisher(String, "/asr/partial_text", 10)
        self.pub_monitor = self.create_publisher(String, "/monitor/events", 50)

        self.sub_audio = self.create_subscription(
            Int16MultiArray, "audio_data", self.on_audio, 50
        )

        self._stop_event = threading.Event()
        self._audio_queue: queue.Queue[bytes | None] = queue.Queue(
            maxsize=self.audio_queue_max_chunks
        )
        self._stream_thread = threading.Thread(target=self._stream_loop, daemon=True)
        self._stream_thread.start()

        self.get_logger().info(
            "VadAsrNode gRPC bridge started: "
            f"server={self.server_addr}:{self.server_port}, "
            f"sr={self.sample_rate}, frame_ms={self.frame_ms}, "
            f"partial={self.emit_partial}"
        )

    def _declare_parameters(self):
        self.declare_parameter("server_addr", "127.0.0.1")
        self.declare_parameter("server_port", 50051)
        self.declare_parameter("grpc_timeout_s", 0.0)
        self.declare_parameter("grpc_max_message_mb", 16)
        self.declare_parameter("reconnect_delay_s", 2.0)
        self.declare_parameter("audio_queue_max_chunks", 200)
        self.declare_parameter("sample_rate", 16000)
        self.declare_parameter("frame_ms", 32)
        self.declare_parameter("aggressiveness", 3)
        self.declare_parameter("pre_speech_ms", 200)
        self.declare_parameter("post_speech_ms", 400)
        self.declare_parameter("threshold", 0.95)
        self.declare_parameter("use_silero", True)
        self.declare_parameter("trigger_consecutive_frames", 5)
        self.declare_parameter("language", "zh")
        self.declare_parameter("emit_partial", False)
        self.declare_parameter("partial_interval_ms", 800)

    def _load_parameters(self):
        self.server_addr = str(self.get_parameter("server_addr").value)
        self.server_port = int(self.get_parameter("server_port").value)
        self.grpc_timeout_s = float(self.get_parameter("grpc_timeout_s").value)
        self.grpc_max_message_mb = int(self.get_parameter("grpc_max_message_mb").value)
        self.reconnect_delay_s = float(self.get_parameter("reconnect_delay_s").value)
        self.audio_queue_max_chunks = int(self.get_parameter("audio_queue_max_chunks").value)
        self.sample_rate = int(self.get_parameter("sample_rate").value)
        self.frame_ms = int(self.get_parameter("frame_ms").value)
        self.aggressiveness = int(self.get_parameter("aggressiveness").value)
        self.pre_speech_ms = int(self.get_parameter("pre_speech_ms").value)
        self.post_speech_ms = int(self.get_parameter("post_speech_ms").value)
        self.threshold = float(self.get_parameter("threshold").value)
        self.use_silero = bool(self.get_parameter("use_silero").value)
        self.trigger_consecutive_frames = int(
            self.get_parameter("trigger_consecutive_frames").value
        )
        self.language = str(self.get_parameter("language").value)
        self.emit_partial = bool(self.get_parameter("emit_partial").value)
        self.partial_interval_ms = int(self.get_parameter("partial_interval_ms").value)

    def on_audio(self, msg: Int16MultiArray):
        if not msg.data:
            return

        pcm_bytes = np.asarray(msg.data, dtype=np.int16).tobytes()
        try:
            self._audio_queue.put_nowait(pcm_bytes)
        except queue.Full:
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                pass

            try:
                self._audio_queue.put_nowait(pcm_bytes)
            except queue.Full:
                self.get_logger().warn("audio queue is full, dropping one chunk")

    def _build_session_config(self) -> vad_asr_pb2.SessionConfig:
        return vad_asr_pb2.SessionConfig(
            sample_rate=self.sample_rate,
            frame_ms=self.frame_ms,
            aggressiveness=self.aggressiveness,
            pre_speech_ms=self.pre_speech_ms,
            post_speech_ms=self.post_speech_ms,
            threshold=self.threshold,
            use_silero=self.use_silero,
            emit_partial=self.emit_partial,
            partial_interval_ms=self.partial_interval_ms,
            trigger_consecutive_frames=self.trigger_consecutive_frames,
            language=self.language,
        )

    def _request_iterator(self) -> Iterator[vad_asr_pb2.StreamingRecognizeRequest]:
        yield vad_asr_pb2.StreamingRecognizeRequest(config=self._build_session_config())

        while not self._stop_event.is_set():
            try:
                item = self._audio_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            if item is None:
                yield vad_asr_pb2.StreamingRecognizeRequest(
                    control=vad_asr_pb2.StreamControl(end_of_stream=True)
                )
                return

            yield vad_asr_pb2.StreamingRecognizeRequest(
                audio=vad_asr_pb2.AudioChunk(pcm_s16le=item)
            )

    def _stream_loop(self):
        target = f"{self.server_addr}:{self.server_port}"
        options = [
            ("grpc.max_send_message_length", self.grpc_max_message_mb * 1024 * 1024),
            ("grpc.max_receive_message_length", self.grpc_max_message_mb * 1024 * 1024),
        ]

        while not self._stop_event.is_set():
            channel = None
            try:
                channel = grpc.insecure_channel(target, options=options)
                grpc.channel_ready_future(channel).result(timeout=5.0)
                stub = vad_asr_pb2_grpc.VadAsrServiceStub(channel)
                self.get_logger().info(f"connected vad_asr grpc service: {target}")

                call_kwargs = {}
                if self.grpc_timeout_s > 0:
                    call_kwargs["timeout"] = self.grpc_timeout_s

                responses = stub.StreamingRecognize(
                    self._request_iterator(),
                    **call_kwargs,
                )
                for response in responses:
                    self._handle_response(response)
                    if self._stop_event.is_set():
                        break
            except grpc.FutureTimeoutError:
                self.get_logger().warn(
                    f"grpc server not ready: {target}, retry after {self.reconnect_delay_s:.1f}s"
                )
            except grpc.RpcError as exc:
                self.get_logger().error(
                    f"grpc stream error: code={exc.code()} details={exc.details()}"
                )
            except Exception as exc:
                self.get_logger().error(f"grpc bridge failed: {type(exc).__name__}: {exc}")
            finally:
                if channel is not None:
                    channel.close()

            if not self._stop_event.is_set():
                time.sleep(self.reconnect_delay_s)

    def _handle_response(self, response: vad_asr_pb2.StreamingRecognizeResponse):
        payload_type = response.WhichOneof("payload")

        if payload_type == "speech_event":
            self.pub_evt.publish(Bool(data=bool(response.speech_event.in_speech)))
            return

        if payload_type == "speech_audio":
            pcm = np.frombuffer(response.speech_audio.pcm_s16le, dtype=np.int16)
            self.pub_pcm.publish(Int16MultiArray(data=pcm.tolist()))
            return

        if payload_type == "partial_text":
            text = response.partial_text.strip()
            if text:
                self.pub_partial.publish(String(data=text))
            return

        if payload_type == "final_result":
            payload = build_asr_payload(
                response.final_result.text,
                request_id=response.final_result.request_id or None,
                source=response.final_result.source or "voice",
                asr_elapsed_ms=response.final_result.asr_elapsed_ms,
            )
            if response.final_result.created_at:
                payload["created_at"] = response.final_result.created_at
            self.pub_text.publish(
                String(data=json.dumps(payload, indent=2, ensure_ascii=False))
            )
            self.pub_monitor.publish(
                String(
                    data=json.dumps(
                        build_monitor_event(
                            "asr_result",
                            payload["requestid"],
                            text=payload["text"],
                            source=payload["source"],
                            asr_elapsed_ms=payload["asr_elapsed_ms"],
                        ),
                        ensure_ascii=False,
                    )
                )
            )
            return

        if payload_type == "error":
            error_text = response.error.strip()
            if error_text:
                self.get_logger().error(f"grpc service error: {error_text}")

    def destroy_node(self):
        self._stop_event.set()
        try:
            self._audio_queue.put_nowait(None)
        except queue.Full:
            pass

        if self._stream_thread.is_alive():
            self._stream_thread.join(timeout=2.0)

        super().destroy_node()


def main():
    rclpy.init()
    node = VadAsrNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
