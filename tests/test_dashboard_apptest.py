from __future__ import annotations

from pathlib import Path
from streamlit.testing.v1 import AppTest

import dashboard.app as app_mod
from iot_bridge.storage import BeltStorage


def test_resolve_location_fallbacks(tmp_path: Path) -> None:
    storage = BeltStorage(db_path=tmp_path / "belt.db", frames_dir=tmp_path / "frames")

    lat, lon, src, is_fb = app_mod._resolve_location(
        {"lat": None, "lon": None},
        [{"lat": -6.8912, "lon": 107.6105}, {"lat": None, "lon": None}],
        storage,
        "belt-01",
    )
    assert (lat, lon, is_fb) == (-6.8912, 107.6105, True)
    assert src == "Lokasi sebelumnya"

    storage.update_phone_gps("belt-01", lat=-6.9001, lon=107.6202, accuracy_m=6.0)
    lat2, lon2, src2, is_fb2 = app_mod._resolve_location(
        {"lat": None, "lon": None},
        [{"lat": None, "lon": None}],
        storage,
        "belt-01",
    )
    assert (lat2, lon2, is_fb2) == (-6.9001, 107.6202, True)
    assert src2 == "GPS HP terakhir"


def test_dashboard_apptest_live_and_simulation_tabs(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "apptest_belt.db"
    frames_dir = tmp_path / "frames"
    monkeypatch.setenv("SQLITE_PATH", str(db_file))
    monkeypatch.setenv("FRAMES_DIR", str(frames_dir))
    monkeypatch.setenv("LLM_ENABLED", "false")

    app_path = Path(__file__).resolve().parent.parent / "dashboard" / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=15).run()
    assert not at.exception

    # Switch segmented control to Simulasi and trigger 16-point demo session
    at.segmented_control(key="data_source_mode").set_value("Simulasi").run()
    assert not at.exception

    at.button(key="btn_sim_full").click().run()
    assert not at.exception
    assert len(at.metric) >= 4


def test_dashboard_gemini_chatbot_context_integration(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "apptest_gemini.db"
    frames_dir = tmp_path / "frames"
    monkeypatch.setenv("SQLITE_DB_PATH", str(db_file))
    monkeypatch.setenv("FRAMES_DIR", str(frames_dir))
    monkeypatch.setenv("LLM_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_KEY", "")

    app_path = Path(__file__).resolve().parent.parent / "dashboard" / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=15).run()
    assert not at.exception

    # Generate simulated telemetry so grounded context is populated
    at.segmented_control(key="data_source_mode").set_value("Simulasi").run()
    at.button(key="btn_sim_full").click().run()
    assert not at.exception

    # Switch to Asisten AI tab and send a question
    at.session_state["main_nav_tabs"] = ":material/smart_toy: Asisten AI"
    at.run()
    assert not at.exception
    assert len(at.chat_input) == 1

    at.chat_input(key="cs_chat_input").set_value("Ringkas kondisi sabuk sekarang").run()
    assert not at.exception
    assert len(at.chat_message) >= 2
