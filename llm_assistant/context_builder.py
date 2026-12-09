"""
Grounded Context Builder untuk Asisten Customer Service LLM
=========================================================
Mengambil hingga 50 data telemetri terakhir dari SQLite (hasil bridging EMQX /
Serial Monitor), menghitung statistik dan tren jarak, serta menyertakan path foto
obstacle terakhir agar LLM menjawab secara masuk akal dan faktual tanpa halusinasi.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from iot_bridge.storage import BeltStorage


def _compute_history_stats(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Menghitung statistik & tren jarak dari 50 data terakhir."""
    distances = [float(ev["distance_cm"]) for ev in events if ev.get("distance_cm") is not None]
    obstacle_count = sum(1 for ev in events if ev.get("cv_label") == "obstacle")
    vibrating_count = sum(1 for ev in events if ev.get("vibrating"))
    gps_fix_count = sum(1 for ev in events if ev.get("gps_fix") or ev.get("location_source") == "phone_gps")
    cam_error_count = sum(
        1 for ev in events if str(ev.get("cv_label", "")).startswith("camera_") or str(ev.get("cv_label", "")).endswith("_err")
    )

    trend = "stabil"
    if len(distances) >= 4:
        mid = len(distances) // 2
        first_avg = sum(distances[:mid]) / len(distances[:mid])
        second_avg = sum(distances[mid:]) / len(distances[mid:])
        diff = second_avg - first_avg
        if diff <= -8.0:
            trend = "mendekat"
        elif diff >= 8.0:
            trend = "menjauh"

    return {
        "record_count": len(events),
        "obstacle_count": obstacle_count,
        "vibrating_count": vibrating_count,
        "gps_available_count": gps_fix_count,
        "cam_error_count": cam_error_count,
        "min_distance_cm": round(min(distances), 1) if distances else None,
        "max_distance_cm": round(max(distances), 1) if distances else None,
        "avg_distance_cm": round(sum(distances) / len(distances), 1) if distances else None,
        "distance_trend": trend,
    }


def serialize_context_for_llm(
    context: dict[str, Any],
    chat_history: list[dict[str, Any]] | None = None,
    max_history_turns: int = 6,
) -> dict[str, Any]:
    """Menyusun payload JSON konteks yang bersih dan siap dikirim ke Gemini/LLM."""
    prompt_context: dict[str, Any] = {
        k: v
        for k, v in context.items()
        if k not in {"latest_frame_path", "latest_obstacle_frame_path"}
    }
    prompt_context["has_obstacle_image"] = bool(
        context.get("latest_obstacle_frame_path") or context.get("latest_frame_path")
    )
    if chat_history:
        trimmed = []
        for item in chat_history[-max_history_turns:]:
            role = str(item.get("role", "")).strip()
            content = str(item.get("content", "")).strip()
            if role in {"user", "assistant"} and content:
                trimmed.append({"role": role, "content": content[:500]})
        if trimmed:
            prompt_context["chat_history"] = trimmed
    return prompt_context


def build_grounded_context(
    storage: BeltStorage,
    session_id: str | None = None,
    stale_after_sec: int = 30,
    history_limit: int = 50,
    device_id: str | None = None,
) -> dict[str, Any]:
    """Merangkai JSON konteks berbasis hingga `history_limit` (default 50) data terbaru di SQLite."""
    latest = storage.get_latest_event(session_id=session_id)
    resolved_dev_id = (
        str(latest.get("device_id"))
        if latest and latest.get("device_id")
        else (device_id or None)
    )
    dev_status = storage.get_device_status(resolved_dev_id) if resolved_dev_id else None
    if latest is None:
        return {
            "data_available": False,
            "is_stale": True,
            "last_updated_seconds_ago": None,
            "session_id": session_id,
            "device_status": dev_status,
            "last_50_count": 0,
            "last_50_stats": _compute_history_stats([]),
            "latest_event": None,
            "recent_summary": storage.get_recent_summary(session_id=session_id),
            "timeline_tail": [],
            "latest_frame_path": None,
            "latest_obstacle_frame_path": None,
        }

    resolved_session = str(latest.get("session_id") or session_id or "")
    age_sec: int | None = None
    is_stale = False
    ts_str = str(latest.get("timestamp") or "")
    if ts_str:
        try:
            dt = datetime.fromisoformat(ts_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age_sec = max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
            is_stale = age_sec > stale_after_sec
        except ValueError:
            is_stale = True

    recent_events = storage.get_recent_events(limit=history_limit, session_id=resolved_session)
    if session_id is None and len(recent_events) < history_limit:
        all_recent = storage.get_recent_events(limit=history_limit, session_id=None)
        if len(all_recent) > len(recent_events):
            recent_events = all_recent

    tail = [
        {
            "event_id": ev.get("event_id"),
            "timestamp": ev.get("timestamp"),
            "trigger_type": ev.get("trigger_type"),
            "distance_cm": ev.get("distance_cm"),
            "cv_label": ev.get("cv_label"),
            "cv_confidence": ev.get("cv_confidence"),
            "vibrating": ev.get("vibrating"),
            "pwm_duty": ev.get("pwm_duty"),
            "haptic_pattern": ev.get("haptic_pattern"),
            "location_source": ev.get("location_source"),
            "lat": ev.get("lat"),
            "lon": ev.get("lon"),
            "waypoint_name": ev.get("waypoint_name"),
        }
        for ev in recent_events
    ]

    obstacle_event = storage.get_latest_obstacle_with_frame(session_id=resolved_session)
    obstacle_frame_path: str | None = None
    if obstacle_event and obstacle_event.get("frame_path"):
        candidate = Path(str(obstacle_event["frame_path"]))
        if candidate.exists():
            obstacle_frame_path = str(candidate)

    latest_frame_path: str | None = None
    if latest.get("frame_path") and Path(str(latest["frame_path"])).exists():
        latest_frame_path = str(latest["frame_path"])

    return {
        "data_available": True,
        "is_stale": is_stale,
        "last_updated_seconds_ago": age_sec,
        "session_id": resolved_session,
        "device_status": dev_status,
        "is_simulated": bool(latest.get("is_simulated", False)),
        "last_50_count": len(tail),
        "last_50_stats": _compute_history_stats(recent_events),
        "latest_event": {
            "event_id": latest.get("event_id"),
            "timestamp": latest.get("timestamp"),
            "device_id": latest.get("device_id"),
            "trigger_type": latest.get("trigger_type"),
            "distance_cm": latest.get("distance_cm"),
            "approach_speed_cm_s": latest.get("approach_speed_cm_s"),
            "lat": latest.get("lat"),
            "lon": latest.get("lon"),
            "location_source": latest.get("location_source"),
            "cv_label": latest.get("cv_label"),
            "cv_confidence": latest.get("cv_confidence"),
            "cv_probs": latest.get("cv_probs"),
            "risk_label": latest.get("risk_label"),
            "risk_confidence": latest.get("risk_confidence"),
            "vibrating": latest.get("vibrating"),
            "pwm_duty": latest.get("pwm_duty"),
            "haptic_pattern": latest.get("haptic_pattern"),
            "waypoint_name": latest.get("waypoint_name"),
        },
        "recent_summary": storage.get_recent_summary(session_id=resolved_session),
        "timeline_tail": tail,
        "latest_frame_path": latest_frame_path,
        "latest_obstacle_frame_path": obstacle_frame_path,
    }
