"""
CLI Perekam Dataset Nyata (EMQX / USB Serial) -> CSV Berlabel
=============================================================
Digunakan saat fase pengumpulan dataset sensor nyata (minimal 150 baris, 3 kelas: Aman, Waspada, Bahaya)
untuk melatih model Scikit-learn Risk Fusion tanpa membuat data dummy.
"""

from __future__ import annotations

import argparse
import csv
import json
import ssl
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

from iot_bridge.config import load_settings

CSV_HEADERS = [
    "timestamp",
    "device_id",
    "event_id",
    "distance_cm",
    "approach_speed_cm_s",
    "prob_obstacle",
    "prob_tangan",
    "prob_tongkat",
    "prob_clear",
    "cv_label",
    "risk_label",
]


class RealDatasetRecorder:
    """Mencatat payload telemetri nyata menjadi baris CSV berlabel untuk training ML."""

    def __init__(self, output_csv: str | Path, target_label: str, max_rows: int = 0) -> None:
        self.output_path = Path(output_csv)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.target_label = target_label.strip()
        self.max_rows = max_rows
        self.rows_written = 0
        self._last_dist: tuple[float, float] | None = None
        self._ensure_header()

    def _ensure_header(self) -> None:
        if not self.output_path.exists() or self.output_path.stat().st_size == 0:
            with self.output_path.open("w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow(CSV_HEADERS)

    def append_payload(self, payload: dict[str, Any]) -> bool:
        if self.max_rows > 0 and self.rows_written >= self.max_rows:
            return False

        dist_val = payload.get("distance_cm")
        if dist_val is None:
            return False
        dist = float(dist_val)

        now_mono = time.monotonic()
        speed = 0.0
        if self._last_dist is not None:
            dt = now_mono - self._last_dist[0]
            if 0.05 <= dt <= 15.0:
                speed = round((self._last_dist[1] - dist) / dt, 2)
        self._last_dist = (now_mono, dist)

        probs = payload.get("cv_probs") or {}
        row = [
            payload.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            payload.get("device_id", "belt-01"),
            payload.get("event_id", ""),
            round(dist, 2),
            speed,
            float(probs.get("obstacle", 0.0)),
            float(probs.get("tangan", 0.0)),
            float(probs.get("tongkat", 0.0)),
            float(probs.get("clear", 0.0)),
            payload.get("cv_label", "unknown"),
            self.target_label,
        ]
        with self.output_path.open("a", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerow(row)
        self.rows_written += 1
        print(f"[{self.rows_written}] Tercatat label={self.target_label} dist={dist:.1f} cm speed={speed:.2f} cm/s")
        return True


def record_from_serial(port: str, baudrate: int, recorder: RealDatasetRecorder) -> None:
    import serial  # impor opsional agar tidak membebani test non-serial

    print(f"Mendengarkan NDJSON nyata dari Serial {port} ({baudrate} baud)...")
    with serial.Serial(port, baudrate, timeout=1.0) as ser:
        while recorder.max_rows == 0 or recorder.rows_written < recorder.max_rows:
            raw_line = ser.readline().decode("utf-8", errors="ignore").strip()
            if not raw_line.startswith("{"):
                continue
            try:
                payload = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            if "distance_cm" in payload:
                recorder.append_payload(payload)


def record_from_mqtt(recorder: RealDatasetRecorder) -> None:
    settings = load_settings()
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    if settings.emqx_username:
        client.username_pw_set(settings.emqx_username, settings.emqx_password)
    if settings.emqx_use_tls:
        client.tls_set_context(ssl.create_default_context())

    def on_connect(cli: mqtt.Client, userdata: Any, flags: Any, rc: Any, props: Any = None) -> None:
        print(f"Terhubung ke EMQX {settings.emqx_host}:{settings.emqx_port}. Merekam label '{recorder.target_label}'...")
        cli.subscribe("smartbelt/+/telemetry", qos=1)

    def on_message(cli: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        recorder.append_payload(payload)
        if recorder.max_rows > 0 and recorder.rows_written >= recorder.max_rows:
            cli.disconnect()

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(settings.emqx_host, settings.emqx_port, keepalive=45)
    client.loop_forever()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Perekam dataset CSV nyata dari sensor sabuk (EMQX atau USB Serial)."
    )
    parser.add_argument("--source", choices=["mqtt", "serial"], default="mqtt")
    parser.add_argument("--label", required=True, choices=["Aman", "Waspada", "Bahaya"])
    parser.add_argument("--output", default="data/raw/risk_dataset_raw.csv")
    parser.add_argument("--max-rows", type=int, default=60, help="0 = rekam terus hingga Ctrl+C")
    parser.add_argument("--port", default="COM3")
    parser.add_argument("--baudrate", type=int, default=115200)
    args = parser.parse_args()

    recorder = RealDatasetRecorder(args.output, target_label=args.label, max_rows=args.max_rows)
    if args.source == "serial":
        record_from_serial(args.port, args.baudrate, recorder)
    else:
        record_from_mqtt(recorder)


if __name__ == "__main__":
    main()
