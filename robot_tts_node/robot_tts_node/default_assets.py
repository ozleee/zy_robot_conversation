from pathlib import Path
from ament_index_python.packages import get_package_share_directory


def resolve_packaged_asset(filename: str) -> str:
    package_dir = Path(__file__).resolve().parent
    candidates = [
        package_dir / "utils" / filename,
        package_dir.parent / "utils" / filename,
    ]
    try:
        share_dir = Path(get_package_share_directory("robot_tts_node"))
        candidates.append(share_dir / "utils" / filename)
    except Exception:
        pass
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(candidates[0])
