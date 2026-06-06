import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    package_share = get_package_share_directory("robot_vad_node")
    config_file = os.path.join(package_share, "config", "vad.yaml")

    return LaunchDescription(
        [
            Node(
                package="robot_vad_node",
                executable="imp_vad_mode",
                name="imp_vad_mode",
                parameters=[config_file],
                output="screen",
            )
        ]
    )
