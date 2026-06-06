from setuptools import setup


package_name = "robot_conversation_bringup"


setup(
    name=package_name,
    version="0.0.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        (
            "share/" + package_name + "/launch",
            [
                "launch/pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py",
                "launch/pipeline_flashhead_facexformer_stream_wake_tts_audio.launch.py",
                "launch/pipeline_flashhead_facexformer_web_text_tts_pcm.launch.py",
                "launch/pipeline_flashhead_facexformer_web_text_tts_audio.launch.py",
            ],
        ),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@todo.todo",
    description="Bringup package for robot conversation pipeline",
    license="MIT",
    tests_require=["pytest"],
)
