"""Pengujian kontrak topik EMQX, penyimpanan SQLite out-of-order, fallback GPS, dan simulator."""

from __future__ import annotations

from pathlib import Path

from dashboard.simulator import WalkingSimulator
from iot_bridge.config import Settings, parse_device_topic, parse_frame_topic
from iot_bridge.emqx_worker import EMQXBridgeWorker
from iot_bridge.storage import BeltStorage
from ml.src.risk_predictor import RiskPredictor


def test_topic_parsers_and_sanitization() -> None:
    assert parse_frame_topic("smartbelt/belt-01/frame/belt01-000142") == ("belt-01", "belt01-000142")
    assert parse_device_topic("smartbelt/belt-01/telemetry") == ("belt-01", "telemetry")

    # Cegah path traversal atau karakter ilegal pada topic/event_id
    assert parse_frame_topic("smartbelt/belt-01/frame/..%2Fetc") is None
    assert parse_frame_topic("smartbelt/belt-01/frame/bad/extra") is None
    assert parse_frame_topic("other/belt-01/frame/ev1") is None


def test_out_of_order_frame_and_telemetry_join(tmp_path: Path) -> None:
    storage = BeltStorage(db_path=tmp_path / "test.db", frames_dir=tmp_path / "frames")
    fake_jpeg = b"\xff\xd8\xff\xe0SIM_JPEG_DATA\xff\xd9"

    # Skenario 1: Frame JPEG tiba lebih dulu sebelum JSON telemetri
    frame_path_1 = storage.upsert_frame(
        event_id="ev-frame-first",
        device_id="belt-01",
        jpeg_bytes=fake_jpeg,
    )
    saved_1 = storage.upsert_telemetry(
        {
            "event_id": "ev-frame-first",
            "device_id": "belt-01",
            "trigger_type": "object_event",
            "distance_cm": 74.5,
            "cv_label": "obstacle",
            "cv_confidence": 0.91,
            "cv_probs": {"obstacle": 0.91, "tangan": 0.03, "tongkat": 0.03, "clear": 0.03},
            "vibrating": True,
            "pwm_duty": 242,
            "haptic_pattern": "fast_pulse",
        }
    )
    assert saved_1["frame_path"] == frame_path_1
    assert Path(frame_path_1).read_bytes() == fake_jpeg
    assert saved_1["cv_label"] == "obstacle"
    assert saved_1["vibrating"] == 1

    # Skenario 2: JSON telemetri tiba lebih dulu sebelum frame JPEG
    storage.upsert_telemetry(
        {
            "event_id": "ev-json-first",
            "device_id": "belt-01",
            "trigger_type": "periodic_3s",
            "distance_cm": 220.0,
            "cv_label": "clear",
            "cv_confidence": 0.95,
            "vibrating": False,
        }
    )
    frame_path_2 = storage.upsert_frame(
        event_id="ev-json-first",
        device_id="belt-01",
        jpeg_bytes=fake_jpeg,
    )
    latest_2 = storage.get_latest_event(device_id="belt-01")
    assert latest_2 is not None
    assert latest_2["event_id"] == "ev-json-first"
    assert latest_2["frame_path"] == frame_path_2
    assert latest_2["cv_label"] == "clear"
    assert latest_2["distance_cm"] == 220.0


def test_worker_indoor_phone_gps_fallback_and_speed(tmp_path: Path) -> None:
    storage = BeltStorage(db_path=tmp_path / "worker.db", frames_dir=tmp_path / "frames")
    predictor = RiskPredictor(model_path=tmp_path / "nonexistent.joblib")
    worker = EMQXBridgeWorker(settings=Settings(), storage=storage, predictor=predictor)

    # Smartphone mengirim GPS fallback untuk demo indoor
    worker.handle_phone_gps_payload("belt-01", {"lat": -6.8915, "lon": 107.6107, "accuracy_m": 6.0})

    # ESP32 mengirim telemetri tanpa gps_fix (di dalam ruangan)
    res = worker.handle_telemetry_payload(
        "belt-01",
        {
            "event_id": "ev-indoor-01",
            "distance_cm": 95.0,
            "gps_fix": False,
            "cv_label": "obstacle",
            "cv_confidence": 0.89,
            "cv_probs": {"obstacle": 0.89, "tangan": 0.04, "tongkat": 0.04, "clear": 0.03},
            "vibrating": True,
            "pwm_duty": 140,
            "haptic_pattern": "medium_pulse",
        },
    )
    assert res["location_source"] == "phone_gps"
    assert abs(float(res["lat"]) - (-6.8915)) < 1e-6
    assert res["risk_source"] == "model_not_trained"


def test_walking_simulator_16_points_and_haptic_rules(tmp_path: Path) -> None:
    storage = BeltStorage(db_path=tmp_path / "sim.db", frames_dir=tmp_path / "frames")
    predictor = RiskPredictor(model_path=tmp_path / "missing.joblib")
    sim = WalkingSimulator(storage=storage, predictor=predictor, device_id="belt-sim-01")

    sid = sim.run_full_demo_session()
    events = storage.get_session_events(sid)
    assert len(events) == 16

    for ev in events:
        assert ev["is_simulated"] is True
        assert ev["frame_path"] is not None
        assert Path(str(ev["frame_path"])).exists()
        if ev["cv_label"] in {"tangan", "tongkat", "clear"}:
            assert ev["vibrating"] is False
            assert ev["pwm_duty"] == 0
        elif ev["cv_label"] == "obstacle":
            assert ev["vibrating"] is True
            assert ev["pwm_duty"] > 0
