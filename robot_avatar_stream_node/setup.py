from setuptools import find_packages, setup


package_name = "robot_avatar_stream_node"


setup(
    name=package_name,
    version="0.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        (
            "share/" + package_name + "/launch",
            ["launch/avatar_stream.launch.py"],
        ),
        ("share/" + package_name + "/config", ["config/avatar_stream.yaml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@todo.todo",
    description="Avatar stream pose publisher from PCM",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "merged_stream_pose_from_pcm_publisher_node = robot_avatar_stream_node.merged_stream_pose_from_pcm_publisher_node:main",
        ],
    },
)
