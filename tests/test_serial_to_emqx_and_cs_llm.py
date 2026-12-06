"""Pengujian bridge Serial Monitor -> EMQX -> SQLite & Customer Service LLM (50 data terakhir)."""

from __future__ import annotations

import json
from pathlib import Path

from iot_bridge.config import Settings
from iot_bridge.emqx_worker import EMQXBridgeWorker
from iot_bridge.serial_to_emqx import parse_esp32_serial_line
from iot_bridge.storage import BeltStorage
from llm_assistant.context_builder import build_grounded_context
from llm_assistant.guardrails import SafeLLMAssistant
from llm_assistant.providers import BaseLLMProvider
from ml.src.risk_predictor import RiskPredictor


class _CustomerServiceSpyProvider(BaseLLMProvider):
    name = "cs_spy"

    def __init__(self) -> None:
        self.last_system_prompt = ""
        self.last_context_json = ""

    def generate(
        self,
        system_prompt: str,
        context_json: str,
        question: str,
        image_path: str | None = None,
    ) -> tuple[str, bool]:
        self.last_system_prompt = system_prompt
        self.last_context_json = context_json
        ctx = json.loads(context_json)
        return (
            f"Customer Service siap membantu! Ditemukan {ctx['last_50_count']} data terakhir.",
            bool(image_path),
        )


def test_parse_esp32_serial_monitor_and_ndjson_lines() -> None:
    hc_line = (
        "[MON t=88112ms] dist=45.2cm (raw=45.0cm, echo=2600us, valid=Y, ready=Y, obj=Y) | "
        "cv=obstacle (0.82, cam_ok=Y, err=none) | vib_D22=ON (continuous_full, pwm=255) | "
        "gps=NO_FIX | mqtt=DOWN"
    )
    parsed = parse_esp32_serial_line(hc_line, device_id="belt-01", seq_hint=1)
    assert parsed is not None
    assert parsed["event_id"] == "belt-01-mon-88112-1"
    assert parsed["sensor_mode"] == "ultrasonic"
    assert parsed["distance_cm"] == 45.2
    assert parsed["cv_label"] == "obstacle"
    assert parsed["cv_confidence"] == 0.82
    assert parsed["vibrating"] is True
    assert parsed["pwm_duty"] == 255
    assert parsed["haptic_pattern"] == "continuous_full"
    assert parsed["gps_fix"] is False

    ndjson_line = json.dumps(
        {
            "event_id": "belt-01-000012",
            "device_id": "belt-01",
            "distance_cm": 112.4,
            "cv_label": "clear",
            "cv_confidence": 0.91,
            "vibrating": False,
        }
    )
    parsed_json = parse_esp32_serial_line(ndjson_line, device_id="belt-01")
    assert parsed_json is not None
    assert parsed_json["event_id"] == "belt-01-000012"
    assert parsed_json["distance_cm"] == 112.4

    assert parse_esp32_serial_line('{"status":"esp32_main_booted"}') is None
    assert parse_esp32_serial_line("E (16) gpio: warning") is None
    assert parse_esp32_serial_line("") is None


def test_emqx_bridge_ingests_60_records_and_cs_llm_receives_last_50(tmp_path: Path) -> None:
    storage = BeltStorage(db_path=tmp_path / "cs50.db", frames_dir=tmp_path / "frames")
    predictor = RiskPredictor(model_path=tmp_path / "missing.joblib")
    worker = EMQXBridgeWorker(settings=Settings(), storage=storage, predictor=predictor)

    # Simulasikan 60 baris Serial Monitor dari esp32_main.ino dikirim melalui topik EMQX
    for idx in range(1, 61):
        dist = 160.0 - idx * 1.5
        is_obs = dist < 100.0
        line = (
            f"[MON t={idx * 500}ms] dist={dist:.1f}cm (raw={dist:.1f}cm, echo=2100us, valid=Y, ready=Y, obj={'Y' if is_obs else 'N'}) | "
            f"cv={'obstacle' if is_obs else 'clear'} (0.84, cam_ok=Y, err=none) | "
            f"vib_D22={'ON' if is_obs else 'OFF'} ({'continuous_full' if is_obs else 'off'}, pwm={255 if is_obs else 0}) | "
            f"gps=NO_FIX | mqtt=DOWN"
        )
        payload = parse_esp32_serial_line(line, device_id="belt-01", seq_hint=idx)
        assert payload is not None
        # Beri timestamp berurutan yang jelas
        payload["timestamp"] = f"2026-12-06T10:{idx // 60:02d}:{idx % 60:02d}+00:00"
        worker.process_mqtt_message(
            "smartbelt/belt-01/telemetry",
            json.dumps(payload).encode("utf-8"),
        )

    context = build_grounded_context(storage, history_limit=50)
    assert context["data_available"] is True
    assert context["last_50_count"] == 50
    assert len(context["timeline_tail"]) == 50
    assert context["last_50_stats"]["record_count"] == 50
    assert context["last_50_stats"]["distance_trend"] == "mendekat"
    # Urutan kronologis: elemen pertama adalah record ke-11 (60 - 50 + 1), elemen terakhir ke-60
    assert context["timeline_tail"][0]["event_id"] == "belt-01-mon-5500-11"
    assert context["timeline_tail"][-1]["event_id"] == "belt-01-mon-30000-60"

    spy = _CustomerServiceSpyProvider()
    cs_assistant = SafeLLMAssistant(primary_provider=spy, enabled=True, include_image=False)
    res = cs_assistant.answer_question("Bagaimana kondisi sabuk saya dari 50 data terakhir?", context)

    assert res.provider_used == "cs_spy"
    assert "Customer Service" in spy.last_system_prompt
    parsed_ctx = json.loads(spy.last_context_json)
    assert len(parsed_ctx["timeline_tail"]) == 50
    assert "50 data terakhir" in res.answer
