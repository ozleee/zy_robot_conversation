from setuptools import find_packages, setup
import os


package_name = "robot_avatar_player_node"

utils_files = [os.path.join("robot_avatar_player_node", "utils", "girl.jpg")]


setup(
    name=package_name,
    version="0.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        (
            "share/" + package_name + "/launch",
            ["launch/avatar_player.launch.py", "launch/audio_player.launch.py"],
        ),
        (
            "share/" + package_name + "/config",
            ["config/avatar_player.yaml", "config/audio_player.yaml"],
        ),
        (os.path.join("share", package_name, "utils"), utils_files),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@todo.todo",
    description="Avatar player node package",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "merged_avatar_stream_player_node = robot_avatar_player_node.merged_avatar_stream_player_node:main",
            "simple_audio_player_node = robot_avatar_player_node.simple_audio_player_node:main",
        ],
    },
)
