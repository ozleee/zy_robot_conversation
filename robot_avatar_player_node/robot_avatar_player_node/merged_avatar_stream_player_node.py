import json
import threading

import rclpy
from std_msgs.msg import String

from robot_avatar_player_node.merged_stream_pose_from_text_avatar_player_node import (
    MergedStreamPoseFromTextAvatarPlayerNode,
)


class MergedAvatarStreamPlayerNode(MergedStreamPoseFromTextAvatarPlayerNode):
    def __init__(self):
        super().__init__()

        if getattr(self, "text_sub", None) is not None:
            self.destroy_subscription(self.text_sub)
            self.text_sub = None

        self.declare_parameter("stream_topic", "/avatar/stream")
        stream_topic = str(self.get_parameter("stream_topic").value).strip()
        self.stream_sub = self.create_subscription(
            String, stream_topic, self.on_stream_event, 100
        )

        self.get_logger().info(f"stream player ready: stream_topic={stream_topic}")

    def _feedback(self, status: str, message: str):
        msg = String()
        msg.data = json.dumps(
            {
                "node": "merged_avatar_stream_player",
                "status": status,
                "message": message,
            },
            ensure_ascii=False,
        )
        self.feedback_pub.publish(msg)
        if status != "played":
            self.get_logger().info(msg.data)

    def on_text(self, msg: String):
        return

    def on_stream_event(self, msg: String):
        try:
            evt = json.loads(msg.data)
        except Exception:
            return

        event_type = str(evt.get("type", "")).strip()
        request_id = str(evt.get("request_id", "")).strip()
        try:
            request_token = int(evt.get("request_token", 0))
        except Exception:
            request_token = 0

        if event_type == "request":
            had_active = self._interrupt_current_stream(clear_queue=True)
            with self.request_state_lock:
                self.current_request_id = request_id
                self.current_request_token = request_token
            self._seen_frame_events = 0
            self.current_request_active = True
            self.req_start_ts = evt.get("request_ts", 0.0) or 0.0
            self.first_audio_evt_ts = 0.0
            self.first_pose_evt_ts = 0.0
            self.first_pair_ts = 0.0
            self.first_play_ts = 0.0
            self._reset_display_frame()
            if had_active:
                self._set_interrupt_grace_window()
            self._feedback(
                "new_request",
                f"switch to request: {request_id}, token={request_token}, "
                f"interrupt_grace_s={self.interrupt_grace_s}",
            )
            return

        if not self._is_request_current(request_token):
            return

        if event_type == "frame":
            self.current_request_active = True
            self._ingest_frame_pose(evt)
            return

        if event_type == "done":
            self._feedback("done", f"{request_id} segment done")
            self.current_request_active = False
            threading.Thread(
                target=self._finalize_request_after_done,
                args=(request_token,),
                daemon=True,
            ).start()
            return

        if event_type in ("interrupt", "cancelled"):
            self.current_request_active = False
            self._interrupt_current_stream(clear_queue=True)
            self._feedback("cancelled", f"{request_id} stream interrupted")
            return

        if event_type == "error":
            self.current_request_active = False
            self._interrupt_current_stream(clear_queue=True)
            self._feedback("error", str(evt.get("message", "stream pose error")))

    def _finalize_request_after_done(self, request_token: int) -> None:
        if self._wait_for_playback_drain(request_token):
            self._reset_display_frame()
            if self._transition_to_listening(request_token):
                self._start_listening_motion(request_token)
        elif self._is_request_current(request_token):
            self._reset_display_frame()


def main(args=None):
    rclpy.init(args=args)
    node = MergedAvatarStreamPlayerNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
