from setuptools import find_packages, setup


package_name = "robot_web_monitor_node"


setup(
    name=package_name,
    version="0.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", ["launch/web_monitor.launch.py"]),
        ("share/" + package_name + "/config", ["config/web_monitor.yaml"]),
    ],
    install_requires=["setuptools", "fastapi", "uvicorn"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@todo.todo",
    description="Web monitor node for robot conversation",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "web_monitor_node = robot_web_monitor_node.web_monitor_node:main",
        ],
    },
)
