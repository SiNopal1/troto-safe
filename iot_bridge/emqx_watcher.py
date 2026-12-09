"""
EMQX MQTT Live Watcher
======================
Utilitas CLI untuk memantau lalu lintas topik MQTT pada broker EMQX Cloud / Lokal
menggunakan konfigurasi dari berkas .env.

Contoh penggunaan:
    python -m iot_bridge.emqx_watcher
    python -m iot_bridge.emqx_watcher --topic "smartbelt/#"
    python -m iot_bridge.emqx_watcher --self-test
"""

from __future__ import annotations

import argparse
import json
import logging
import ssl
import sys
import time
from datetime import datetime
from typing import Any

import paho.mqtt.client as mqtt

from iot_bridge.config import Settings, load_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("emqx_watcher")


def format_payload_preview(raw_payload: bytes, max_text_len: int = 500) -> str:
    """Memformat payload MQTT menjadi teks/JSON yang rapi atau ringkasan biner."""
    if not raw_payload:
        return "<empty>"

    if raw_payload.startswith(b"\xff\xd8\xff"):
        return f"<JPEG binary: {len(raw_payload)} bytes>"

    try:
        text = raw_payload.decode("utf-8")
    except UnicodeDecodeError:
        return f"<binary: {len(raw_payload)} bytes>"

    stripped = text.strip()
    if stripped.startswith(("{", "[")):
        try:
            parsed = json.loads(stripped)
            formatted = json.dumps(parsed, ensure_ascii=False, indent=2)
            if len(formatted) > max_text_len:
                return formatted[:max_text_len] + "\n... (truncated)"
            return formatted
        except json.JSONDecodeError:
            pass

    if len(text) > max_text_len:
        return text[:max_text_len] + "... (truncated)"
    return text


def build_watcher_client(
    settings: Settings,
    topic: str = "#",
    qos: int = 0,
    insecure_tls: bool = False,
    on_formatted_message: Any | None = None,
) -> mqtt.Client:
    """Membangun klien Paho MQTT v2 untuk memantau topik EMQX."""
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"emqx-watcher-{settings.device_id}-{int(time.time())}",
    )
    if settings.emqx_username:
        client.username_pw_set(settings.emqx_username, settings.emqx_password)

    if settings.emqx_use_tls:
        if settings.emqx_ca_cert:
            client.tls_set(ca_certs=settings.emqx_ca_cert)
        else:
            ctx = ssl.create_default_context()
            if insecure_tls:
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            client.tls_set_context(ctx)

    def on_connect(cli: mqtt.Client, userdata: Any, flags: Any, rc: Any, props: Any = None) -> None:
        if rc == 0 or str(rc) == "Success":
            logger.info(
                "Terhubung ke EMQX %s:%s (TLS=%s) | Subscribe: %s (QoS=%d)",
                settings.emqx_host,
                settings.emqx_port,
                settings.emqx_use_tls,
                topic,
                qos,
            )
            cli.subscribe(topic, qos=qos)
        else:
            logger.error("Koneksi ke EMQX ditolak (rc=%s)", rc)

    def on_disconnect(cli: mqtt.Client, userdata: Any, flags: Any, rc: Any, props: Any = None) -> None:
        if rc != 0 and str(rc) != "Normal disconnection":
            logger.warning("Terputus dari EMQX (rc=%s). Mencoba reconnect...", rc)
        else:
            logger.info("Koneksi EMQX ditutup dengan normal.")

    def on_message(cli: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        preview = format_payload_preview(msg.payload)
        retain_tag = " [RETAIN]" if msg.retain else ""
        output = f"[{ts}] {msg.topic} (qos={msg.qos}{retain_tag}, {len(msg.payload)}B)\n{preview}"
        if on_formatted_message is not None:
            on_formatted_message(msg.topic, preview, output)
        else:
            print(output, flush=True)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    return client


def run_self_test(settings: Settings, insecure_tls: bool = False) -> bool:
    """Menguji koneksi, subscribe, publish, dan penerimaan pesan pada broker EMQX."""
    test_topic = f"smartbelt/{settings.device_id}/watcher_test"
    received: list[str] = []

    def _capture(topic: str, preview: str, _output: str) -> None:
        if topic == test_topic:
            received.append(preview)

    client = build_watcher_client(
        settings=settings,
        topic=test_topic,
        qos=1,
        insecure_tls=insecure_tls,
        on_formatted_message=_capture,
    )

    subscribed = {"ok": False}

    def _on_sub(cli: mqtt.Client, userdata: Any, mid: int, reason_codes: Any, props: Any = None) -> None:
        subscribed["ok"] = True

    client.on_subscribe = _on_sub
    client.connect(settings.emqx_host, settings.emqx_port, keepalive=15)
    client.loop_start()

    deadline = time.monotonic() + 8.0
    while not subscribed["ok"] and time.monotonic() < deadline:
        time.sleep(0.1)

    if not subscribed["ok"]:
        client.loop_stop()
        client.disconnect()
        logger.error("Self-test gagal: tidak berhasil subscribe ke %s", test_topic)
        return False

    payload = json.dumps({"status": "watcher_ok", "ts": int(time.time())})
    client.publish(test_topic, payload, qos=1)

    deadline = time.monotonic() + 5.0
    while not received and time.monotonic() < deadline:
        time.sleep(0.1)

    client.loop_stop()
    client.disconnect()

    if received:
        logger.info("Self-test BERHASIL: pesan diterima di topik %s", test_topic)
        return True

    logger.error("Self-test gagal: pesan tidak diterima dalam batas waktu.")
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EMQX MQTT Live Watcher")
    parser.add_argument(
        "--topic",
        default="#",
        help="Filter topik MQTT yang dipantau (default: '#' untuk semua topik)",
    )
    parser.add_argument("--qos", type=int, default=0, choices=[0, 1, 2], help="QoS subscribe (default: 0)")
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Lewati verifikasi sertifikat TLS (hanya untuk debugging)",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Jalankan uji koneksi + pub/sub singkat lalu keluar",
    )
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.self_test:
        return 0 if run_self_test(settings, insecure_tls=args.insecure) else 1

    client = build_watcher_client(
        settings=settings,
        topic=args.topic,
        qos=args.qos,
        insecure_tls=args.insecure,
    )
    logger.info("Menghubungkan watcher ke EMQX %s:%s ...", settings.emqx_host, settings.emqx_port)
    client.connect(settings.emqx_host, settings.emqx_port, keepalive=45)

    try:
        client.loop_forever()
    except KeyboardInterrupt:
        logger.info("Watcher dihentikan oleh pengguna.")
        client.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
