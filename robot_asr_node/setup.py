from setuptools import find_packages, setup
import os


package_name = "robot_asr_node"

checkpoint_dir = os.path.join("robot_asr_node", "checkpoints", "SenseVoiceSmall")
checkpoint_files = [
    os.path.join(checkpoint_dir, "model.pt"),
    os.path.join(checkpoint_dir, "config.yaml"),
    os.path.join(checkpoint_dir, "configuration.json"),
    os.path.join(checkpoint_dir, "am.mvn"),
    os.path.join(checkpoint_dir, "tokens.json"),
    os.path.join(checkpoint_dir, "chn_jpn_yue_eng_ko_spectok.bpe.model"),
]


setup(
    name=package_name,
    version="0.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", ["launch/asr.launch.py"]),
        ("share/" + package_name + "/config", ["config/asr.yaml"]),
        (
            os.path.join("share", package_name, "checkpoints", "SenseVoiceSmall"),
            checkpoint_files,
        ),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@todo.todo",
    description="ASR node based on SenseVoice",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "asr_node = robot_asr_node.asr_node:main",
        ],
    },
)
