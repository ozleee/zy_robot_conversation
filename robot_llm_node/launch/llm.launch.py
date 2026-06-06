import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    package_share = get_package_share_directory("robot_llm_node")
    config_file = os.path.join(package_share, "config", "llm.yaml")

    return LaunchDescription(
        [
            Node(
                package="robot_llm_node",
                executable="vlm_node",
                name="vlm_node",
                parameters=[config_file],
                output="screen",
            )
        ]
    )
