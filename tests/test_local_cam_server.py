"""Pengujian server penerima kamera localhost (ESP32-CAM -> localhost -> BeltStorage)."""

from __future__ import annotations

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

from iot_bridge.config import PROJECT_ROOT, load_settings
from iot_bridge.local_cam_server import (
    LocalCamUdpResponder,
    create_local_cam_server,
    normalize_cam_capture_url,
)
from iot_bridge.storage import BeltStorage


def test_local_cam_server_upload_preview_and_storage_join(tmp_path: Path) -> None:
    storage = BeltStorage(db_path=tmp_path / "telemetry.db", frames_dir=tmp_path / "frames")
    server, _state = create_local_cam_server(host="127.0.0.1", port=0, storage=storage)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # 1. Health & root viewer aktif; /latest.jpg belum ada frame -> 404
        res_health = requests.get(f"{base_url}/health", timeout=3)
        assert res_health.status_code == 200
        assert res_health.json()["status"] == "ok"

        res_root = requests.get(f"{base_url}/", timeout=3)
        assert res_root.status_code == 200
        assert "Kamera ESP32-CAM" in res_root.text

        res_empty = requests.get(f"{base_url}/latest.jpg", timeout=3)
        assert res_empty.status_code == 404

        # 2. Payload non-JPEG harus ditolak dengan status 400
        res_bad = requests.post(
            f"{base_url}/upload?device_id=belt-01&event_id=ev_bad",
            data=b"NOT_A_JPEG",
            headers={"Content-Type": "image/jpeg"},
            timeout=3,
        )
        assert res_bad.status_code == 400

        # 3. Upload JPEG valid dari trigger uart_scan -> tersimpan ke /latest.jpg & BeltStorage
        fake_jpeg = b"\xff\xd8\xff\xe0SIMULATED_CAM_FRAME\xff\xd9"
        res_up = requests.post(
            f"{base_url}/upload?device_id=belt-01&event_id=ev_9001&label=obstacle&conf=0.87&trigger=uart_scan",
            data=fake_jpeg,
            headers={"Content-Type": "image/jpeg"},
            timeout=3,
        )
        assert res_up.status_code == 200
        up_json = res_up.json()
        assert up_json["ok"] is True
        assert up_json["event_id"] == "ev_9001"
        assert up_json["frames_received"] == 1

        res_latest = requests.get(f"{base_url}/latest.jpg", timeout=3)
        assert res_latest.status_code == 200
        assert res_latest.content == fake_jpeg

        res_status = requests.get(f"{base_url}/status.json", timeout=3)
        assert res_status.status_code == 200
        st_json = res_status.json()
        assert st_json["has_frame"] is True
        assert st_json["frames_received"] == 1
        assert st_json["latest"]["label"] == "obstacle"

        latest_preview_file = tmp_path / "frames" / "latest_localhost.jpg"
        assert latest_preview_file.exists()
        assert latest_preview_file.read_bytes() == fake_jpeg

        latest_ev = storage.get_latest_event(device_id="belt-01")
        assert latest_ev is not None
        assert latest_ev["event_id"] == "ev_9001"
        assert latest_ev["cv_label"] == "obstacle"
        assert latest_ev["frame_path"] is not None
        assert Path(str(latest_ev["frame_path"])).exists()

        # 4. Telemetri EMQX yang tiba belakangan tetap mempertahankan frame_path (out-of-order merge)
        merged = storage.upsert_telemetry(
            {
                "event_id": "ev_9001",
                "device_id": "belt-01",
                "distance_cm": 45.0,
                "cv_label": "obstacle",
                "cv_confidence": 0.91,
                "vibrating": True,
                "pwm_duty": 240,
                "haptic_pattern": "fast_pulse",
            }
        )
        assert merged["frame_path"] == latest_ev["frame_path"]
        assert merged["distance_cm"] == 45.0
        assert merged["vibrating"] == 1

        # 5. live_push non-obstacle memperbarui /latest.jpg tanpa menambah baris duplikat di telemetry_events
        live_jpeg = b"\xff\xd8\xff\xe0LIVE_PUSH_FRAME\xff\xd9"
        res_live = requests.post(
            f"{base_url}/upload?device_id=belt-01&event_id=live_1_2000&label=untrained_capture&conf=0.0&trigger=live_push",
            data=live_jpeg,
            headers={"Content-Type": "image/jpeg"},
            timeout=3,
        )
        assert res_live.status_code == 200
        assert res_live.json()["persisted_frame_path"] is None
        assert requests.get(f"{base_url}/latest.jpg", timeout=3).content == live_jpeg
        assert requests.get(f"{base_url}/status.json", timeout=3).json()["frames_received"] == 2

        summary = storage.get_recent_summary()
        assert summary["event_count"] == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_udp_auto_discovery_and_anchored_paths(monkeypatch) -> None:
    # Pastikan path default selalu mengarah ke PROJECT_ROOT meski dijalankan dari subfolder dashboard/
    monkeypatch.chdir(PROJECT_ROOT / "dashboard")
    settings = load_settings()
    assert settings.sqlite_db_path == PROJECT_ROOT / "data/runtime/telemetry.db"
    assert settings.frames_dir == PROJECT_ROOT / "data/runtime/frames"

    responder = LocalCamUdpResponder(http_port=8000, host="127.0.0.1", discovery_port=0)
    responder.start()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(2.0)
            client.sendto(b"SMARTBELT_DISCOVER_V1", ("127.0.0.1", responder.bound_port))
            data, _addr = client.recvfrom(128)
            assert data.decode("utf-8") == "SMARTBELT_SERVER_V1:8000"
    finally:
        responder.stop()


def test_http_pull_mode_fetches_raw_esp32_cam_frames(tmp_path: Path) -> None:
    assert normalize_cam_capture_url("10.60.102.170") == "http://10.60.102.170/capture"
    assert normalize_cam_capture_url("http://10.60.102.170/") == "http://10.60.102.170/capture"

    mock_jpeg = b"\xff\xd8\xff\xe0RAW_ESP32_CAPTURE_4059\xff\xd9"

    class _MockEspCamHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:
            if self.path.startswith("/capture"):
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(mock_jpeg)))
                self.end_headers()
                self.wfile.write(mock_jpeg)
            else:
                self.send_response(404)
                self.end_headers()

    mock_cam = ThreadingHTTPServer(("127.0.0.1", 0), _MockEspCamHandler)
    mock_cam_port = mock_cam.server_address[1]
    cam_thread = threading.Thread(target=mock_cam.serve_forever, daemon=True)
    cam_thread.start()

    storage = BeltStorage(db_path=tmp_path / "pull.db", frames_dir=tmp_path / "frames")
    server, _state = create_local_cam_server(
        host="127.0.0.1",
        port=0,
        storage=storage,
        pull_interval_sec=0.15,
    )
    srv_port = server.server_address[1]
    base_url = f"http://127.0.0.1:{srv_port}"
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    try:
        cfg_res = requests.post(
            f"{base_url}/pull-config",
            json={
                "cam_url": f"127.0.0.1:{mock_cam_port}",
                "enabled": True,
                "save_all_frames": True,
            },
            timeout=3,
        )
        assert cfg_res.status_code == 200

        deadline = time.time() + 3.0
        got_frame = False
        while time.time() < deadline:
            r = requests.get(f"{base_url}/latest.jpg", timeout=2)
            if r.status_code == 200 and r.content == mock_jpeg:
                got_frame = True
                break
            time.sleep(0.1)

        assert got_frame is True
        st = requests.get(f"{base_url}/status.json", timeout=2).json()
        assert st["latest"]["trigger"] == "http_pull"
        assert st["saved_captures_count"] >= 1
        assert len(list((tmp_path / "frames" / "captures").glob("*.jpg"))) >= 1

        # Uji endpoint /stream.mjpg mengirim multipart/x-mixed-replace frame JPEG
        stream_res = requests.get(f"{base_url}/stream.mjpg", stream=True, timeout=3)
        assert stream_res.status_code == 200
        assert "multipart/x-mixed-replace" in stream_res.headers.get("Content-Type", "")
        chunk = next(stream_res.iter_content(chunk_size=512))
        stream_res.close()
        assert b"Content-Type: image/jpeg" in chunk
        assert mock_jpeg in chunk
    finally:
        server.shutdown()
        server.server_close()
        srv_thread.join(timeout=2)
        mock_cam.shutdown()
        mock_cam.server_close()
        cam_thread.join(timeout=2)
