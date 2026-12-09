from __future__ import annotations

import json
from types import SimpleNamespace

from iot_bridge.config import Settings
from iot_bridge.emqx_watcher import build_watcher_client, format_payload_preview


def test_format_payload_preview_variants() -> None:
    assert format_payload_preview(b"") == "<empty>"
    assert format_payload_preview(b"\xff\xd8\xff\xe0abc") == "<JPEG binary: 7 bytes>"
    assert format_payload_preview(b"\x80\x81\x82") == "<binary: 3 bytes>"

    json_preview = format_payload_preview(b'{"distance_cm": 42, "ok": true}')
    parsed = json.loads(json_preview)
    assert parsed == {"distance_cm": 42, "ok": True}

    long_text = b"a" * 600
    truncated = format_payload_preview(long_text, max_text_len=100)
    assert truncated.endswith("... (truncated)")
    assert len(truncated) < 130


def test_build_watcher_client_and_message_dispatch() -> None:
    settings = Settings(
        device_id="belt-01",
        emqx_host="example.emqxsl.com",
        emqx_port=8883,
        emqx_username="mike",
        emqx_password="echo",
        emqx_use_tls=True,
    )
    captured: list[tuple[str, str, str]] = []
    client = build_watcher_client(
        settings=settings,
        topic="smartbelt/#",
        qos=1,
        on_formatted_message=lambda t, p, o: captured.append((t, p, o)),
    )

    msg = SimpleNamespace(
        topic="smartbelt/belt-01/telemetry",
        payload=b'{"distance_cm": 75}',
        qos=1,
        retain=False,
    )
    client.on_message(client, None, msg)

    assert len(captured) == 1
    assert captured[0][0] == "smartbelt/belt-01/telemetry"
    assert '"distance_cm": 75' in captured[0][1]
    assert "smartbelt/belt-01/telemetry (qos=1, 19B)" in captured[0][2]
