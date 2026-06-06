import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def _config(package_name: str, filename: str) -> str:
    return os.path.join(get_package_share_directory(package_name), "config", filename)


def generate_launch_description():
    return LaunchDescription(
        [
            Node(
                package="robot_sound_priority_face_track_node",
                executable="sound_priority_face_track_node",
                name="sound_priority_face_track_node",
                parameters=[
                    _config("robot_sound_priority_face_track_node", "sound_priority_face_track.yaml")
                ],
                output="screen",
            )
        ]
    )
