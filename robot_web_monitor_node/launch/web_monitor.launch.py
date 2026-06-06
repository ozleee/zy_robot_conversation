import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    package_share = get_package_share_directory("robot_web_monitor_node")
    config_file = os.path.join(package_share, "config", "web_monitor.yaml")

    return LaunchDescription(
        [
            Node(
                package="robot_web_monitor_node",
                executable="web_monitor_node",
                name="web_monitor_node",
                parameters=[config_file],
                output="screen",
            )
        ]
    )
