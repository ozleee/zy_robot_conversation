import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    package_share = get_package_share_directory("robot_tts_node")
    config_file = os.path.join(package_share, "config", "tts.yaml")
    reference_audio = os.path.join(package_share, "utils", "zy_aigei_com.mp3")

    return LaunchDescription(
        [
            Node(
                package="robot_tts_node",
                executable="raw_pcm_tts_forward_node",
                name="raw_pcm_tts_forward_node",
                parameters=[config_file, {"reference_audio": reference_audio}],
                output="screen",
            )
        ]
    )
