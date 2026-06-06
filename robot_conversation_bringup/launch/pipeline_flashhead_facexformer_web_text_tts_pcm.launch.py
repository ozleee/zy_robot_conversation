import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def _config(package_name: str, filename: str) -> str:
    return os.path.join(get_package_share_directory(package_name), "config", filename)


def generate_launch_description():
    nodes = [
        Node(
            package="robot_llm_node",
            executable="vlm_node",
            name="vlm_node",
            parameters=[_config("robot_llm_node", "llm.yaml")],
            output="log",
        ),
        Node(
            package="robot_tts_node",
            executable="raw_pcm_tts_forward_node",
            name="raw_pcm_tts_forward_node",
            parameters=[_config("robot_tts_node", "tts.yaml")],
            output="screen",
        ),
        Node(
            package="robot_avatar_stream_node",
            executable="merged_stream_pose_from_pcm_publisher_node",
            name="merged_stream_pose_from_pcm_publisher_node",
            parameters=[_config("robot_avatar_stream_node", "avatar_stream.yaml")],
            output="screen",
        ),
        Node(
            package="robot_avatar_player_node",
            executable="merged_avatar_stream_player_node",
            name="merged_avatar_stream_player_node",
            parameters=[_config("robot_avatar_player_node", "avatar_player.yaml")],
            output="screen",
        ),
    ]

    enable_web_monitor = os.getenv("ENABLE_WEB_MONITOR_UI", "false").strip().lower()
    if enable_web_monitor in ("1", "true", "yes", "y", "on"):
        nodes.append(
            Node(
                package="robot_web_monitor_node",
                executable="web_monitor_node",
                name="web_monitor_node",
                parameters=[_config("robot_web_monitor_node", "web_monitor.yaml")],
                output="screen",
            )
        )

    return LaunchDescription(nodes)
