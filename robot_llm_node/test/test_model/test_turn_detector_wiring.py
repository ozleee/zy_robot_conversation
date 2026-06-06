from pathlib import Path


NODE_SOURCE = Path(__file__).resolve().parents[1] / "robot_llm_node" / "llm_streamer_node.py"


def test_llm_streamer_uses_local_turn_detector_config_from_yaml_parameters():
    source = NODE_SOURCE.read_text(encoding="utf-8")

    assert (
        "from robot_llm_node.utils.ten_turn_detection import TurnDetector, TurnDetectorConfig"
        in source
    )
    assert "self.declare_parameter('turn_detection_base_url'" in source
    assert "self.declare_parameter('turn_detection_api_key'" in source
    assert "self.declare_parameter('turn_detection_model'" in source
    assert "turn_detection_base_url = self.get_parameter('turn_detection_base_url')" in source
    assert "turn_detection_api_key = self.get_parameter('turn_detection_api_key')" in source
    assert "turn_detection_model = self.get_parameter('turn_detection_model')" in source
    assert "TurnDetectorConfig(" in source
    assert "model_name=turn_detection_model" in source
    assert "base_url=turn_detection_base_url" in source
    assert "api_key=turn_detection_api_key" in source
    assert "self.turn_detector = TurnDetector(turn_detector_config)" in source
