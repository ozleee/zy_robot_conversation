from setuptools import find_packages, setup


package_name = "robot_vad_asr_node"


setup(
    name=package_name,
    version="0.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", ["launch/vad_asr.launch.py"]),
        ("share/" + package_name + "/config", ["config/vad_asr.yaml"]),
    ],
    install_requires=["setuptools", "grpcio", "protobuf"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@todo.todo",
    description="Combined VAD and ASR node",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "vad_asr_node = robot_vad_asr_node.vad_asr_node:main",
        ],
    },
)
