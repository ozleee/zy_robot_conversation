from pathlib import Path

from setuptools import find_packages, setup


package_name = "robot_sound_priority_face_track_node"
package_root = Path(__file__).parent


def collect_data_files(source_dir: str, install_dir: str) -> list[tuple[str, list[str]]]:
    root = package_root / source_dir
    results: list[tuple[str, list[str]]] = []
    if not root.exists():
        return results
    for directory in sorted(p for p in root.rglob("*") if p.is_dir()):
        files = sorted(
            str(path)
            for path in directory.iterdir()
            if path.is_file() and "__pycache__" not in path.parts
        )
        if not files:
            continue
        relative_dir = directory.relative_to(root)
        target_dir = Path("share") / package_name / install_dir / relative_dir
        results.append((str(target_dir), files))
    return results


data_files = [
    ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
    ("share/" + package_name, ["package.xml"]),
    ("share/" + package_name + "/launch", ["launch/sound_priority_face_track.launch.py"]),
    ("share/" + package_name + "/config", ["config/sound_priority_face_track.yaml"]),
]
data_files.extend(collect_data_files("data", "data"))


setup(
    name=package_name,
    version="0.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=data_files,
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="zy0049-lr",
    maintainer_email="zy0049-lr@todo.todo",
    description="Sound-priority face tracking node with stable same-name confirmation",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "sound_priority_face_track_node = "
            "robot_sound_priority_face_track_node.sound_priority_face_track_node:main",
        ],
    },
)
