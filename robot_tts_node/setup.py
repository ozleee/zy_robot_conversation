from setuptools import find_packages, setup
import os


package_name = "robot_tts_node"

utils_files = [os.path.join("robot_tts_node", "utils", "zy_aigei_com.mp3")]


setup(
    name=package_name,
    version="0.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", ["launch/tts.launch.py"]),
        ("share/" + package_name + "/config", ["config/tts.yaml"]),
        (os.path.join("share", package_name, "utils"), utils_files),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@todo.todo",
    description="TTS forwarding node",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "raw_pcm_tts_forward_node = robot_tts_node.raw_pcm_tts_forward_node:main",
            "test_tts_grpc_client = robot_tts_node.test_tts_grpc_client:main",
        ],
    },
)
