import functools
import json
import math
import os
import queue
import threading
import time
import uuid
from collections import deque

import numpy as np
import rclpy
import soundfile as sf
from ament_index_python.packages import get_package_share_directory
from rclpy.node import Node
from scipy.signal import resample_poly
from std_msgs.msg import Int16MultiArray, MultiArrayDimension, String
from robot_conversation_common.monitor_protocol import build_monitor_event
from robot_tts_node.default_assets import resolve_packaged_asset

try:
    import tritonclient.grpc as grpcclient_sync
    from tritonclient.utils import InferenceServerException, np_to_triton_dtype

    TRITON_AVAILABLE = True
except Exception:
    grpcclient_sync = None
    InferenceServerException = Exception
    np_to_triton_dtype = None
    TRITON_AVAILABLE = False


class UserData:
    def __init__(self):
        self._completed_requests = queue.Queue()
        self._first_chunk_time = None
        self._second_chunk_time = None
        self._start_time = None

    def record_start_time(self):
        self._start_time = time.time()


def callback(user_data, result, error):
    if not error:
        if user_data._first_chunk_time is None:
            user_data._first_chunk_time = time.time()
        elif user_data._second_chunk_time is None:
            user_data._second_chunk_time = time.time()

    if error:
        user_data._completed_requests.put(error)
    else:
        user_data._completed_requests.put(result)


def stream_callback(user_data_map, user_data_lock, result, error):
    request_id = None
    if error:
        print(f"An error occurred in the stream callback: {error}")
    else:
        request_id = result.get_response().id

    if not request_id:
        return

    with user_data_lock:
        user_data = user_data_map.get(request_id)
    if user_data:
        callback(user_data, result, error)
    else:
        print(f"Warning: Could not find user_data for request_id {request_id}")


class RawPCMForwardNode(Node):
    def __init__(self):
        super().__init__("raw_pcm_tts_forward_node")

        self.declare_parameter("server_addr", "192.168.150.2")
        self.declare_parameter("server_port", 18001)
        self.declare_parameter("model_name", "cosyvoice3")
        self.declare_parameter("reference_audio", "")
        self.declare_parameter("reference_text", "")
        self.declare_parameter("mode", "streaming")
        self.declare_parameter("grpc_output_sr", 24000)
        self.declare_parameter("grpc_timeout_s", 120.0)
        self.declare_parameter("use_spk2info_cache", False)
        self.declare_parameter("warmup_enabled", True)
        self.declare_parameter("warmup_texts", ["你好", "今天天气不错", "哈哈哈哈", "太好笑了"])
        self.declare_parameter("target_sr", 16000)
        self.declare_parameter("target_ch", 1)
        self.declare_parameter("enable_benchmark_log", False)
        self.declare_parameter("in_topic", "/tts/text")
        self.declare_parameter("interrupt_topic", "/vlm/interrupt")
        self.declare_parameter("out_topic", "tts_data")
        self.declare_parameter("status_topic", "tts_status")
        self.declare_parameter("clear_audio_topic", "clear_audio_buffer")

        self.interrupt = False
        self.interrupt_lock = threading.Lock()

        self.text_queues = {}
        self.queue_lock = threading.Lock()
        self.current_request_id = None
        self.current_processing_request_id = None

        self.tts_thread = None
        self.stop_tts_event = threading.Event()

        self.grpc_client = None
        self.grpc_user_data_map = {}
        self.grpc_user_data_lock = threading.Lock()
        self.reference_waveform = None
        self.reference_sample_rate = 16000

        self._init_grpc_client()
        self._warm_up()

        interrupt_topic = str(self.get_parameter("interrupt_topic").value)
        in_topic = str(self.get_parameter("in_topic").value)
        out_topic = str(self.get_parameter("out_topic").value)
        status_topic = str(self.get_parameter("status_topic").value)
        clear_audio_topic = str(self.get_parameter("clear_audio_topic").value)

        self.interrupt_sub = self.create_subscription(
            String, interrupt_topic, self.get_interrupt, 10
        )
        self.text_sub = self.create_subscription(String, in_topic, self.on_text, 10)
        self.audio_pub = self.create_publisher(Int16MultiArray, out_topic, 10)
        self.status_pub = self.create_publisher(String, status_topic, 10)
        self.clear_audio_pub = self.create_publisher(String, clear_audio_topic, 10)
        self.monitor_pub = self.create_publisher(String, "/monitor/events", 50)

        self.get_logger().info(
            "RawPCM TTS forwarder ready "
            f"(Triton gRPC streaming, in={in_topic}, out={out_topic})"
        )

    def _resolve_reference_audio_path(self, configured_path: str) -> str:
        path = (configured_path or "").strip()
        if not path:
            return resolve_packaged_asset("zy_aigei_com.mp3")
        if os.path.isabs(path) and os.path.exists(path):
            return path

        candidate_paths = [
            path,
            os.path.join(os.path.dirname(os.path.abspath(__file__)), path),
        ]
        try:
            candidate_paths.append(
                os.path.join(get_package_share_directory("robot_tts_node"), path)
            )
        except Exception:
            pass
        for candidate in candidate_paths:
            if os.path.exists(candidate):
                return candidate
        return path

    def _build_pcm_msg(self, pcm: np.ndarray | None, request_id: str, status: str = "chunk"):
        msg = Int16MultiArray()
        msg.layout.dim = [
            MultiArrayDimension(label=f"request_id:{request_id or ''}", size=0, stride=0),
            MultiArrayDimension(label=f"status:{status}", size=0, stride=0),
        ]
        if pcm is not None and pcm.size:
            msg.data = pcm.tolist()
        else:
            msg.data = []
        return msg

    def _has_pending_text_locked(self) -> bool:
        return bool(
            self.current_request_id
            and self.current_request_id in self.text_queues
            and self.text_queues[self.current_request_id]
        )

    def _start_tts_thread_locked(self) -> bool:
        if self.tts_thread is not None and self.tts_thread.is_alive():
            return False
        if not self._has_pending_text_locked():
            return False
        request_id = self.current_request_id
        self.stop_tts_event.clear()
        self.tts_thread = threading.Thread(target=self._process_text_queue, daemon=True)
        self.tts_thread.start()
        self.get_logger().info(f"Started new TTS processing thread for request {request_id}")
        return True

    def get_interrupt(self, msg):
        try:
            data = json.loads(msg.data)
            if data.get("status", "") != "interrupt":
                return

            interrupt_request_id = data.get("requestid", "")
            with self.interrupt_lock:
                self.interrupt = True

            self.stop_tts_event.set()

            with self.queue_lock:
                self.text_queues.clear()
                self.current_request_id = None
                self.current_processing_request_id = None

            clear_msg = String()
            clear_msg.data = "clear"
            self.clear_audio_pub.publish(clear_msg)

            self.get_logger().info(
                f"TTS interrupted for request {interrupt_request_id} - cleared all pending text"
            )
        except Exception as e:
            self.get_logger().error(f"Error processing interrupt message: {e}")

    def _init_grpc_client(self):
        if not TRITON_AVAILABLE:
            self.get_logger().error(
                "tritonclient is not available. Please install Triton gRPC client."
            )
            return

        reference_audio = self._resolve_reference_audio_path(
            str(self.get_parameter("reference_audio").value)
        )
        reference_text = str(self.get_parameter("reference_text").value)
        if not reference_audio:
            self.get_logger().error(
                "Parameter 'reference_audio' is empty. TTS service requires reference audio."
            )
            return
        if not os.path.exists(reference_audio):
            self.get_logger().error(f"reference_audio not found: {reference_audio}")
            return
        if not reference_text:
            self.get_logger().error(
                "Parameter 'reference_text' is empty. TTS service requires reference text."
            )
            return

        try:
            self.reference_waveform, self.reference_sample_rate = self._load_audio(
                reference_audio, target_sample_rate=16000
            )
            server_addr = str(self.get_parameter("server_addr").value)
            server_port = int(self.get_parameter("server_port").value)
            server_url = f"{server_addr}:{server_port}"

            self.grpc_client = grpcclient_sync.InferenceServerClient(url=server_url, verbose=False)
            self.grpc_client.start_stream(
                callback=functools.partial(
                    stream_callback,
                    self.grpc_user_data_map,
                    self.grpc_user_data_lock,
                )
            )
            self.get_logger().info(
                f"Connected Triton gRPC server: {server_url}, "
                f"model={self.get_parameter('model_name').value}"
            )
        except Exception as e:
            self.get_logger().error(
                f"Failed to init Triton gRPC client: {type(e).__name__}: {e}"
            )
            self.grpc_client = None

    def _warm_up(self):
        if not bool(self.get_parameter("warmup_enabled").value):
            return
        if not self.grpc_client:
            return

        try:
            self.get_logger().info("[tts node] start model warm up")
            warm_texts = list(self.get_parameter("warmup_texts").value)
            for text in warm_texts:
                self._run_grpc_stream_request(
                    text=text,
                    parent_request_id=None,
                    publish_audio=False,
                    enforce_request_guard=False,
                )
            self.get_logger().info("[tts node] complete model warm up")
        except Exception as e:
            self.get_logger().error(f"[tts node] Failure: model warm up\n{e}")

    def on_text(self, msg: String):
        try:
            data = json.loads(msg.data)
            text = data.get("text", "").strip()
            request_id = data.get("requestid", "")
        except (json.JSONDecodeError, KeyError):
            text = msg.data.strip()
            request_id = str(hash(text))

        if not text:
            return

        with self.interrupt_lock:
            if self.interrupt:
                self.interrupt = False
                self.get_logger().info("Ignoring text due to interrupt")
                return

        is_new_request = request_id != self.current_request_id
        if is_new_request:
            with self.queue_lock:
                self.text_queues.clear()
                self.current_request_id = request_id
                self.text_queues[request_id] = deque()

            self.stop_tts_event.set()

            clear_msg = String()
            clear_msg.data = "clear"
            self.clear_audio_pub.publish(clear_msg)

            self.get_logger().info(f"New request detected: {request_id}, clearing old queues")

        with self.queue_lock:
            if request_id not in self.text_queues:
                self.text_queues[request_id] = deque()
            self.text_queues[request_id].append(text)

        with self.queue_lock:
            started = self._start_tts_thread_locked()

        if started:
            return

        if is_new_request:
            self.get_logger().info(
                f"Queued replacement request {request_id} while current TTS thread is stopping"
            )
        else:
            self.stop_tts_event.clear()
            self.get_logger().info(
                f"Received new text for request {request_id} {text} while TTS thread is running"
            )

    def _process_text_queue(self):
        while not self.stop_tts_event.is_set():
            with self.queue_lock:
                if (
                    not self.current_request_id
                    or self.current_request_id not in self.text_queues
                    or not self.text_queues[self.current_request_id]
                ):
                    break
                text = self.text_queues[self.current_request_id].popleft()
                self.current_processing_request_id = self.current_request_id

            with self.interrupt_lock:
                if self.interrupt:
                    self.get_logger().info("TTS processing interrupted")
                    break

            if self.current_processing_request_id != self.current_request_id:
                self.get_logger().info(
                    f"Request changed from {self.current_processing_request_id} "
                    f"to {self.current_request_id}, stopping processing"
                )
                break

            self._speak_interruptible(text, self.current_processing_request_id)

        self.get_logger().info("TTS processing thread finished")

        with self.queue_lock:
            restarted = self._start_tts_thread_locked()
        if restarted:
            self.get_logger().info("Restarted TTS processing thread for queued request")

    def _speak_interruptible(self, text: str, request_id: str = None):
        with self.interrupt_lock:
            if self.interrupt:
                self.interrupt = False
                self.get_logger().info(
                    f"tts has been interrupt before processing: {text[:20]}..."
                )
                return

        if self.stop_tts_event.is_set():
            self.get_logger().info(f"tts stopped by stop event before processing: {text[:20]}...")
            return

        if request_id and request_id != self.current_request_id:
            self.get_logger().info(f"Request changed during processing, skipping: {text[:20]}...")
            return

        if not self.grpc_client:
            self._status("error", "grpc client not ready")
            return

        self._status("request", f'{text[:24]}{"..." if len(text) > 24 else ""}')

        bench_enabled = bool(self.get_parameter("enable_benchmark_log").value)
        target_sr = int(self.get_parameter("target_sr").value)
        t_req_start = time.perf_counter()
        t_stream_start = time.perf_counter()
        t_stream_end = 0.0
        first_packet_delay_ms = None
        audio_samples_out = 0

        try:
            synth_ret = self._run_grpc_stream_request(
                text=text,
                parent_request_id=request_id,
                publish_audio=True,
                enforce_request_guard=True,
            )
            t_stream_end = time.perf_counter()
            first_packet_delay_ms = synth_ret["first_packet_delay_ms"]
            audio_samples_out = synth_ret["audio_samples_out"]
            if synth_ret["aborted"]:
                return

            if request_id:
                self._publish_monitor_event(
                    "tts_first_packet",
                    request_id,
                    elapsed_ms=first_packet_delay_ms,
                    audio_samples_out=audio_samples_out,
                    model_name=str(self.get_parameter("model_name").value),
                    server_addr=str(self.get_parameter("server_addr").value),
                    server_port=int(self.get_parameter("server_port").value),
                )

            self.audio_pub.publish(self._build_pcm_msg(None, request_id or "", status="done"))

            if bench_enabled:
                total_ms = (time.perf_counter() - t_req_start) * 1000.0
                stream_ms = (
                    (t_stream_end - t_stream_start) * 1000.0
                    if t_stream_end > t_stream_start
                    else 0.0
                )
                audio_sec = (
                    audio_samples_out / float(max(1, target_sr))
                    if audio_samples_out > 0
                    else 0.0
                )
                e2e_rtf = ((total_ms / 1000.0) / audio_sec) if audio_sec > 1e-6 else 0.0
                stream_rtf = ((stream_ms / 1000.0) / audio_sec) if audio_sec > 1e-6 else 0.0
                rid = request_id or "no_request_id"
                if first_packet_delay_ms is not None:
                    self.get_logger().info(
                        f"[tts_benchmark] request_id={rid} "
                        f"first_packet_delay_ms={first_packet_delay_ms:.2f}"
                    )
                self.get_logger().info(
                    f"[tts_benchmark] request_id={rid} audio_sec={audio_sec:.3f} "
                    f"stream_ms={stream_ms:.2f} e2e_ms={total_ms:.2f} "
                    f"stream_rtf={stream_rtf:.3f} e2e_rtf={e2e_rtf:.3f}"
                )

            if not self.stop_tts_event.is_set():
                with self.interrupt_lock:
                    if not self.interrupt:
                        self._status("done", "ok")

        except Exception as e:
            self._status("error", f"{type(e).__name__}: {e}")

    def _to_int16_interleaved(self, waveform: np.ndarray, target_ch: int) -> np.ndarray:
        pcm = np.clip(waveform, -32768, 32767).astype(np.int16)
        if target_ch == 1:
            return pcm

        frame_count = pcm.shape[0]
        out = np.empty(frame_count * target_ch, dtype=np.int16)
        for ch in range(target_ch):
            out[ch::target_ch] = pcm
        return out

    def _build_grpc_inputs(self, target_text: str):
        waveform = self.reference_waveform
        if waveform is None or waveform.size == 0:
            raise RuntimeError("reference waveform is empty")

        reference_text = str(self.get_parameter("reference_text").value)
        use_spk2info_cache = bool(self.get_parameter("use_spk2info_cache").value)

        lengths = np.array([[len(waveform)]], dtype=np.int32)
        samples = waveform.reshape(1, -1).astype(np.float32)

        inputs = [
            grpcclient_sync.InferInput(
                "reference_wav", samples.shape, np_to_triton_dtype(samples.dtype)
            ),
            grpcclient_sync.InferInput(
                "reference_wav_len", lengths.shape, np_to_triton_dtype(lengths.dtype)
            ),
            grpcclient_sync.InferInput("reference_text", [1, 1], "BYTES"),
            grpcclient_sync.InferInput("target_text", [1, 1], "BYTES"),
        ]
        inputs[0].set_data_from_numpy(samples)
        inputs[1].set_data_from_numpy(lengths)
        ref_text_np = np.array([reference_text], dtype=object).reshape((1, 1))
        tgt_text_np = np.array([target_text], dtype=object).reshape((1, 1))
        inputs[2].set_data_from_numpy(ref_text_np)
        inputs[3].set_data_from_numpy(tgt_text_np)

        outputs = [grpcclient_sync.InferRequestedOutput("waveform")]
        if use_spk2info_cache:
            inputs = inputs[-1:]
        return inputs, outputs

    def _run_grpc_stream_request(
        self,
        text: str,
        parent_request_id: str = None,
        publish_audio: bool = True,
        enforce_request_guard: bool = True,
    ):
        if not self.grpc_client:
            raise RuntimeError("grpc client not initialized")

        model_name = str(self.get_parameter("model_name").value)
        target_sr = int(self.get_parameter("target_sr").value)
        target_ch = int(self.get_parameter("target_ch").value)
        grpc_output_sr = int(self.get_parameter("grpc_output_sr").value)
        grpc_timeout_s = float(self.get_parameter("grpc_timeout_s").value)

        rid = str(uuid.uuid4())
        inputs, outputs = self._build_grpc_inputs(text)

        user_data = UserData()
        user_data.record_start_time()
        with self.grpc_user_data_lock:
            self.grpc_user_data_map[rid] = user_data

        self.grpc_client.async_stream_infer(
            model_name,
            inputs,
            request_id=rid,
            outputs=outputs,
            enable_empty_final_response=True,
        )

        first_packet_delay_ms = None
        audio_samples_out = 0
        aborted = False
        chunk_count = 0
        wait_start = time.perf_counter()

        try:
            while True:
                if self.stop_tts_event.is_set():
                    aborted = True
                    break

                with self.interrupt_lock:
                    if self.interrupt:
                        aborted = True
                        break

                if (
                    enforce_request_guard
                    and parent_request_id
                    and parent_request_id != self.current_request_id
                ):
                    aborted = True
                    break

                if (time.perf_counter() - wait_start) > grpc_timeout_s:
                    raise TimeoutError(f"gRPC stream timeout after {grpc_timeout_s:.1f}s")

                try:
                    result = user_data._completed_requests.get(timeout=0.2)
                except queue.Empty:
                    continue

                if isinstance(result, InferenceServerException):
                    raise RuntimeError(f"InferenceServerException: {result}")

                response = result.get_response()
                final_param = response.parameters.get("triton_final_response")
                final = bool(final_param.bool_param) if final_param else False
                if final:
                    break

                audio_chunk_np = result.as_numpy("waveform")
                if audio_chunk_np is None:
                    continue
                audio_chunk = audio_chunk_np.reshape(-1)
                if audio_chunk.size == 0:
                    continue

                if first_packet_delay_ms is None:
                    first_packet_delay_ms = (time.perf_counter() - wait_start) * 1000.0

                pcm = self._waveform_to_target_pcm(
                    audio_chunk,
                    src_sr=grpc_output_sr,
                    target_sr=target_sr,
                    target_ch=target_ch,
                )
                if publish_audio and pcm.size:
                    chunk_count += 1
                    if chunk_count <= 3 or (chunk_count % 20) == 0:
                        self.get_logger().info(
                            "[tts_stream] "
                            f"request_id={parent_request_id or 'none'} chunk={chunk_count} "
                            f"samples={int(pcm.size)} first_packet_delay_ms="
                            f"{first_packet_delay_ms:.1f}"
                        )
                    self.audio_pub.publish(
                        self._build_pcm_msg(pcm, parent_request_id or "", status="chunk")
                    )
                audio_samples_out += int(pcm.size // max(1, target_ch))

        finally:
            with self.grpc_user_data_lock:
                self.grpc_user_data_map.pop(rid, None)

        self.get_logger().info(
            "[tts_stream] "
            f"request_id={parent_request_id or 'none'} finished "
            f"aborted={aborted} chunks={chunk_count} audio_samples_out={audio_samples_out}"
        )

        return {
            "first_packet_delay_ms": first_packet_delay_ms,
            "audio_samples_out": audio_samples_out,
            "aborted": aborted,
        }

    def _load_audio(self, wav_path: str, target_sample_rate: int = 16000):
        try:
            waveform, sample_rate = sf.read(wav_path)
        except Exception as sf_err:
            try:
                import torchaudio

                audio_tensor, sample_rate = torchaudio.load(wav_path)
                waveform = audio_tensor.numpy().T
            except Exception as ta_err:
                raise RuntimeError(
                    f"Failed to load audio '{wav_path}' with both soundfile and torchaudio. "
                    f"soundfile error: {sf_err}; torchaudio error: {ta_err}"
                ) from ta_err

        waveform = np.asarray(waveform)
        if waveform.ndim == 2:
            if waveform.shape[0] < waveform.shape[1]:
                waveform = waveform.T
            waveform = waveform.mean(axis=1)
        elif waveform.ndim != 1:
            waveform = waveform.reshape(-1)

        if sample_rate != target_sample_rate:
            gcd_value = math.gcd(sample_rate, target_sample_rate)
            up = target_sample_rate // gcd_value
            down = sample_rate // gcd_value
            waveform = resample_poly(waveform.astype(np.float32), up, down)

        return waveform.astype(np.float32), target_sample_rate

    def _waveform_to_target_pcm(
        self, waveform: np.ndarray, src_sr: int, target_sr: int, target_ch: int
    ):
        audio = np.asarray(waveform, dtype=np.float32).reshape(-1)
        if src_sr != target_sr and audio.size:
            gcd_value = math.gcd(src_sr, target_sr)
            up = target_sr // gcd_value
            down = src_sr // gcd_value
            audio = resample_poly(audio, up, down).astype(np.float32)

        audio = np.clip(audio, -1.0, 1.0)
        audio = (audio * 32767.0).astype(np.int16)
        return self._to_int16_interleaved(audio, target_ch)

    def _status(self, status: str, message: str):
        status_msg = String()
        status_msg.data = (
            f'{{"node":"raw_pcm_tts","status":"{status}","message":"{message}"}}'
        )
        self.status_pub.publish(status_msg)
        if status in ("request", "error", "done"):
            self.get_logger().info(status_msg.data)

    def _publish_monitor_event(self, event_type: str, request_id: str, **payload):
        if not request_id:
            return
        self.monitor_pub.publish(
            String(
                data=json.dumps(
                    build_monitor_event(event_type, request_id, **payload),
                    ensure_ascii=False,
                )
            )
        )

    def destroy_node(self):
        try:
            if self.grpc_client:
                self.grpc_client.stop_stream()
                self.grpc_client.close()
        except Exception as e:
            self.get_logger().warn(
                f"Error while closing gRPC client: {type(e).__name__}: {e}"
            )
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = RawPCMForwardNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
