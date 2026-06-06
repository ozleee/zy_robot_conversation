from setuptools import find_packages, setup


package_name = "robot_llm_node"


setup(
    name=package_name,
    version="0.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", ["launch/llm.launch.py"]),
        ("share/" + package_name + "/config", ["config/llm.yaml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@example.com",
    description="LLM streaming node",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "vlm_node = robot_llm_node.llm_streamer_node:main",
        ],
    },
)
