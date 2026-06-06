import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_asr_payload(
    text: str,
    request_id: str | None = None,
    source: str = "voice",
    asr_elapsed_ms: float | None = None,
) -> Dict[str, Any]:
    normalized_source = (source or "voice").strip().lower() or "voice"
    if asr_elapsed_ms is None:
        asr_elapsed_ms = 0.0 if normalized_source == "web" else None

    payload: Dict[str, Any] = {
        "requestid": request_id or str(uuid.uuid4()),
        "text": text or "",
        "source": normalized_source,
        "created_at": _utc_now_iso(),
    }
    if asr_elapsed_ms is not None:
        payload["asr_elapsed_ms"] = float(asr_elapsed_ms)
    return payload


def parse_asr_payload(raw: str) -> Dict[str, Any]:
    raw = raw or ""
    try:
        data = json.loads(raw)
    except Exception:
        return {
            "requestid": "",
            "text": raw.strip(),
            "source": "voice",
            "created_at": None,
        }
    if not isinstance(data, dict):
        raise ValueError("asr payload must be a json object")

    parsed = {
        "requestid": str(data.get("requestid", "")).strip(),
        "text": str(data.get("text", "")).strip(),
        "source": str(data.get("source", "voice")).strip().lower() or "voice",
        "created_at": data.get("created_at"),
    }
    if "asr_elapsed_ms" in data and data.get("asr_elapsed_ms") is not None:
        parsed["asr_elapsed_ms"] = float(data["asr_elapsed_ms"])
    return parsed


def build_monitor_event(event_type: str, request_id: str, **payload: Any) -> Dict[str, Any]:
    return {
        "type": str(event_type),
        "requestid": str(request_id),
        "ts": _utc_now_iso(),
        "payload": payload,
    }
