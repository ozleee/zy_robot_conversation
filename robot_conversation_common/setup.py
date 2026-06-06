from setuptools import find_packages, setup


package_name = "robot_conversation_common"


setup(
    name=package_name,
    version="0.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@todo.todo",
    description="Common utilities for robot conversation nodes",
    license="MIT",
    tests_require=["pytest"],
)
