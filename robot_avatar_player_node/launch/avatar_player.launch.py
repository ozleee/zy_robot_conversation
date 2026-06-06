import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    package_share = get_package_share_directory("robot_avatar_player_node")
    config_file = os.path.join(package_share, "config", "avatar_player.yaml")
    default_image = os.path.join(package_share, "utils", "girl.jpg")

    return LaunchDescription(
        [
            Node(
                package="robot_avatar_player_node",
                executable="merged_avatar_stream_player_node",
                name="merged_avatar_stream_player_node",
                parameters=[config_file, {"default_image_path": default_image}],
                output="screen",
            )
        ]
    )
