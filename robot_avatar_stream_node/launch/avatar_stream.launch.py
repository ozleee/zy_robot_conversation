import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    package_share = get_package_share_directory("robot_avatar_stream_node")
    config_file = os.path.join(package_share, "config", "avatar_stream.yaml")

    return LaunchDescription(
        [
            Node(
                package="robot_avatar_stream_node",
                executable="merged_stream_pose_from_pcm_publisher_node",
                name="merged_stream_pose_from_pcm_publisher_node",
                parameters=[config_file],
                output="screen",
            )
        ]
    )
