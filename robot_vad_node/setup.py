from setuptools import find_packages, setup


package_name = "robot_vad_node"


setup(
    name=package_name,
    version="0.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", ["launch/vad.launch.py"]),
        ("share/" + package_name + "/config", ["config/vad.yaml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@todo.todo",
    description="Voice activity detection node",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "imp_vad_mode = robot_vad_node.imp_vad_node:main",
        ],
    },
)
