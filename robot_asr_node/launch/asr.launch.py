import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    package_share = get_package_share_directory("robot_asr_node")
    config_file = os.path.join(package_share, "config", "asr.yaml")

    return LaunchDescription(
        [
            Node(
                package="robot_asr_node",
                executable="asr_node",
                name="asr_node",
                parameters=[config_file],
                output="screen",
            )
        ]
    )
