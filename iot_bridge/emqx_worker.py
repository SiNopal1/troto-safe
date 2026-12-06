"""
Worker Penerima EMQX Cloud / Lokal & Risk Fusion Engine
=======================================================
Mendengarkan topik smartbelt/+/telemetry, smartbelt/+/frame/+, smartbelt/+/phone_gps,
dan smartbelt/+/status. Menggabungkan koordinat indoor fallback, menghitung kecepatan
mendekat, menjalankan Scikit-learn RiskPredictor, dan menyimpan ke SQLite WAL.
"""

from __future__ import annotations

import json
import logging
import ssl
import time
from datetime import datetime, timezone
from typing import Any

import paho.mqtt.client as mqtt

from iot_bridge.config import (
    Settings,
    load_settings,
    parse_device_topic,
    parse_frame_topic,
    sanitize_identifier,
)
from iot_bridge.storage import BeltStorage, utc_now_iso
from ml.src.risk_predictor import RiskPredictor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("emqx_worker")


class EMQXBridgeWorker:
    """Pengolah pesan EMQX yang mendukung TLS, fallback GPS indoor, dan join frame via event_id."""

    def __init__(
        self,
        settings: Settings,
        storage: BeltStorage,
        predictor: RiskPredictor,
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.predictor = predictor
        self._last_distance_state: dict[str, tuple[float, float]] = {}

    def _compute_approach_speed(self, device_id: str, distance_cm: float | None) -> float:
        """Menghitung laju mendekat (cm/detik). Nilai positif berarti objek semakin dekat."""
        if distance_cm is None:
            return 0.0
        now_mono = time.monotonic()
        prev = self._last_distance_state.get(device_id)
        self._last_distance_state[device_id] = (now_mono, float(distance_cm))
        if not prev:
            return 0.0
        dt = now_mono - prev[0]
        if dt <= 0.05 or dt > 15.0:
            return 0.0
        return round((prev[1] - float(distance_cm)) / dt, 2)

    def handle_telemetry_payload(self, device_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Memproses payload JSON telemetri, melengkapi fallback GPS & Risk ML, lalu menyimpan ke SQLite."""
        safe_dev = sanitize_identifier(device_id, "device_id")
        event_id = sanitize_identifier(str(payload.get("event_id", "")), "event_id")

        dist_raw = payload.get("distance_cm")
        distance_cm = float(dist_raw) if dist_raw is not None else None
        approach_speed = self._compute_approach_speed(safe_dev, distance_cm)

        gps_fix = bool(payload.get("gps_fix", False))
        lat = payload.get("lat")
        lon = payload.get("lon")
        location_source = str(payload.get("location_source", "gps_neo6m" if gps_fix else "no_fix"))

        if not gps_fix or lat is None or lon is None:
            fallback = self.storage.get_fresh_phone_gps(safe_dev)
            if fallback is not None:
                lat = fallback["lat"]
                lon = fallback["lon"]
                location_source = "phone_gps"

        cv_probs = payload.get("cv_probs") or {}
        if isinstance(cv_probs, str):
            try:
                cv_probs = json.loads(cv_probs)
            except json.JSONDecodeError:
                cv_probs = {}

        risk_res = self.predictor.predict(
            {
                "distance_cm": distance_cm if distance_cm is not None else 400.0,
                "approach_speed_cm_s": approach_speed,
                "prob_obstacle": float(cv_probs.get("obstacle", 0.0)),
                "prob_tangan": float(cv_probs.get("tangan", 0.0)),
                "prob_tongkat": float(cv_probs.get("tongkat", 0.0)),
                "prob_clear": float(cv_probs.get("clear", 0.0)),
            }
        )

        record = {
            "event_id": event_id,
            "session_id": payload.get("session_id"),
            "timestamp": payload.get("timestamp") or utc_now_iso(),
            "device_id": safe_dev,
            "trigger_type": payload.get("trigger_type", "periodic_3s"),
            "distance_cm": distance_cm,
            "approach_speed_cm_s": approach_speed,
            "lat": lat,
            "lon": lon,
            "location_source": location_source,
            "gps_fix": gps_fix,
            "cv_label": payload.get("cv_label", "unknown"),
            "cv_confidence": float(payload.get("cv_confidence", 0.0) or 0.0),
            "cv_probs": cv_probs,
            "risk_label": risk_res["risk_label"],
            "risk_confidence": risk_res["risk_confidence"],
            "risk_source": risk_res["risk_source"],
            "vibrating": bool(payload.get("vibrating", False)),
            "pwm_duty": int(payload.get("pwm_duty", 0) or 0),
            "haptic_pattern": payload.get("haptic_pattern", "off"),
            "is_simulated": bool(payload.get("is_simulated", False)),
        }
        return self.storage.upsert_telemetry(record)

    def handle_frame_payload(self, device_id: str, event_id: str, jpeg_bytes: bytes) -> str:
        """Menyimpan frame biner JPEG yang dikirim oleh ESP32-CAM ke disk & SQLite."""
        return self.storage.upsert_frame(
            event_id=event_id,
            device_id=device_id,
            jpeg_bytes=jpeg_bytes,
        )

    def handle_phone_gps_payload(self, device_id: str, payload: dict[str, Any]) -> None:
        lat = payload.get("lat")
        lon = payload.get("lon")
        if lat is None or lon is None:
            return
        acc = payload.get("accuracy_m")
        self.storage.update_phone_gps(
            device_id=device_id,
            lat=float(lat),
            lon=float(lon),
            accuracy_m=float(acc) if acc is not None else None,
        )

    def handle_status_payload(self, device_id: str, payload: dict[str, Any]) -> None:
        status = str(payload.get("status", "unknown"))
        self.storage.update_device_status(device_id=device_id, status=status, details=payload)

    def process_mqtt_message(self, topic: str, raw_payload: bytes) -> None:
        """Router tunggal untuk pesan MQTT masuk (mudah diuji tanpa broker aktif)."""
        frame_match = parse_frame_topic(topic)
        if frame_match is not None:
            dev_id, ev_id = frame_match
            saved_path = self.handle_frame_payload(dev_id, ev_id, raw_payload)
            logger.info("Frame JPEG disimpan [%s]: %s (%d byte)", ev_id, saved_path, len(raw_payload))
            return

        dev_match = parse_device_topic(topic)
        if dev_match is None:
            logger.debug("Topik diabaikan: %s", topic)
            return

        dev_id, channel = dev_match
        try:
            data = json.loads(raw_payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.warning("Payload JSON tidak valid pada %s: %s", topic, exc)
            return

        if channel == "telemetry":
            res = self.handle_telemetry_payload(dev_id, data)
            logger.info(
                "Telemetri [%s] trigger=%s dist=%s cv=%s vibrating=%s risk=%s",
                res.get("event_id"),
                res.get("trigger_type"),
                res.get("distance_cm"),
                res.get("cv_label"),
                res.get("vibrating"),
                res.get("risk_label"),
            )
        elif channel == "phone_gps":
            self.handle_phone_gps_payload(dev_id, data)
            logger.info("Fallback GPS HP diperbarui untuk %s", dev_id)
        elif channel == "status":
            self.handle_status_payload(dev_id, data)
            logger.info("Status perangkat %s -> %s", dev_id, data.get("status"))

    def build_mqtt_client(self) -> mqtt.Client:
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"sic8-worker-{self.settings.device_id}-{int(time.time())}",
        )
        if self.settings.emqx_username:
            client.username_pw_set(self.settings.emqx_username, self.settings.emqx_password)
        if self.settings.emqx_use_tls:
            if self.settings.emqx_ca_cert:
                client.tls_set(ca_certs=self.settings.emqx_ca_cert)
            else:
                ctx = ssl.create_default_context()
                client.tls_set_context(ctx)

        def on_connect(cli: mqtt.Client, userdata: Any, flags: Any, rc: Any, props: Any = None) -> None:
            logger.info("Terhubung ke EMQX %s:%s (rc=%s)", self.settings.emqx_host, self.settings.emqx_port, rc)
            cli.subscribe(
                [
                    ("smartbelt/+/telemetry", 1),
                    ("smartbelt/+/frame/+", 0),
                    ("smartbelt/+/phone_gps", 1),
                    ("smartbelt/+/status", 1),
                ]
            )

        def on_message(cli: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
            try:
                self.process_mqtt_message(msg.topic, msg.payload)
            except Exception as exc:
                logger.exception("Gagal memproses pesan topik %s: %s", msg.topic, exc)

        client.on_connect = on_connect
        client.on_message = on_message
        return client

    def run_forever(self) -> None:
        client = self.build_mqtt_client()
        logger.info("Menghubungkan ke EMQX %s:%s ...", self.settings.emqx_host, self.settings.emqx_port)
        client.connect(self.settings.emqx_host, self.settings.emqx_port, keepalive=45)
        client.loop_forever()


def main() -> None:
    settings = load_settings()
    storage = BeltStorage(db_path=settings.sqlite_db_path, frames_dir=settings.frames_dir)
    predictor = RiskPredictor(model_path=settings.risk_model_path)
    worker = EMQXBridgeWorker(settings=settings, storage=storage, predictor=predictor)
    worker.run_forever()


if __name__ == "__main__":
    main()
