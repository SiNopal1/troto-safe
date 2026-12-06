"""
Bridge Serial Monitor ESP32 Main -> EMQX MQTT -> SQLite / Streamlit
===================================================================
Membaca output Serial Monitor dari firmware/esp32_main/esp32_main.ino (baik
baris status berkala `[MON t=...]` tiap 500 ms maupun payload JSON NDJSON) lewat
kabel USB (COM port), menormalkannya menjadi JSON telemetri standar, lalu
mem-publish ke broker EMQX pada topik `smartbelt/{device_id}/telemetry`.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import ssl
import time
from typing import Any

import paho.mqtt.client as mqtt
import serial

from iot_bridge.config import (
    Settings,
    load_settings,
    sanitize_identifier,
    topic_status,
    topic_telemetry,
)
from iot_bridge.storage import utc_now_iso

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("serial_to_emqx")

_MON_TIME_RE = re.compile(r"\[MON\s+t=(\d+)ms\]")
_MON_HC_RE = re.compile(
    r"dist=([-+]?\d+(?:\.\d+)?)cm\s*\(raw=([-+]?\d+(?:\.\d+)?)cm,\s*echo=([-+]?\d+)us,\s*valid=([YN]),\s*ready=([YN]),\s*obj=([YN])\)"
)
_MON_IR_RE = re.compile(
    r"sensor=IR\(GPIO\d+=(HIGH|LOW),\s*obj=([YN]),\s*dist=([-+]?\d+(?:\.\d+)?)cm,\s*ready=([YN])\)"
)
_MON_CV_RE = re.compile(
    r"cv=([A-Za-z0-9_-]+)\s*\(([-+]?\d+(?:\.\d+)?),\s*cam_ok=([YN]),\s*err=([^)]+)\)"
)
_MON_VIB_RE = re.compile(
    r"vib_D\d+=(ON|OFF)\s*\(([^,]+),\s*pwm=(\d+)\)"
)
_MON_GPS_RE = re.compile(r"gps=(FIX|NO_FIX)")


def parse_esp32_serial_line(
    line: str,
    device_id: str = "belt-01",
    seq_hint: int | None = None,
) -> dict[str, Any] | None:
    """
    Mem-parsing 1 baris Serial Monitor dari esp32_main.ino menjadi payload JSON
    telemetri yang kompatibel dengan EMQXBridgeWorker & BeltStorage.
    """
    raw = (line or "").strip()
    if not raw:
        return None

    safe_dev = sanitize_identifier(device_id, "device_id")

    # 1. Jalur NDJSON lengkap dari esp32_main.ino
    if raw.startswith("{") and raw.endswith("}"):
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(obj, dict) or not obj.get("event_id") or "distance_cm" not in obj:
            return None
        obj.setdefault("device_id", safe_dev)
        obj.setdefault("timestamp", utc_now_iso())
        return obj

    # 2. Jalur baris monitor berkala `[MON t=...ms] ...`
    time_match = _MON_TIME_RE.search(raw)
    if time_match is None:
        return None

    uptime_ms = int(time_match.group(1))
    hc_match = _MON_HC_RE.search(raw)
    ir_match = _MON_IR_RE.search(raw)

    distance_cm: float | None = None
    sensor_mode = "unknown"
    extra_sensor: dict[str, Any] = {}
    if hc_match is not None:
        distance_cm = float(hc_match.group(1))
        sensor_mode = "ultrasonic"
        extra_sensor = {
            "distance_raw_cm": float(hc_match.group(2)),
            "echo_us": int(hc_match.group(3)),
            "ultrasonic_valid": hc_match.group(4) == "Y",
            "obj_detected": hc_match.group(6) == "Y",
        }
    elif ir_match is not None:
        distance_cm = float(ir_match.group(3))
        sensor_mode = "ir_2led"
        extra_sensor = {
            "ir_gpio": ir_match.group(1),
            "ir_detected": ir_match.group(2) == "Y",
        }
    else:
        return None

    cv_label = "unknown"
    cv_confidence = 0.0
    cam_ok = False
    cam_err = "unknown"
    cv_match = _MON_CV_RE.search(raw)
    if cv_match is not None:
        cv_label = cv_match.group(1).strip()
        cv_confidence = float(cv_match.group(2))
        cam_ok = cv_match.group(3) == "Y"
        cam_err = cv_match.group(4).strip()

    vibrating = False
    haptic_pattern = "off"
    pwm_duty = 0
    vib_match = _MON_VIB_RE.search(raw)
    if vib_match is not None:
        vibrating = vib_match.group(1) == "ON"
        haptic_pattern = vib_match.group(2).strip()
        pwm_duty = int(vib_match.group(3))

    gps_match = _MON_GPS_RE.search(raw)
    gps_fix = (gps_match.group(1) == "FIX") if gps_match is not None else False

    ev_suffix = f"{uptime_ms}-{seq_hint}" if seq_hint is not None else str(uptime_ms)
    event_id = sanitize_identifier(f"{safe_dev}-mon-{ev_suffix}", "event_id")

    probs = {"obstacle": 0.0, "tangan": 0.0, "tongkat": 0.0, "clear": 0.0}
    if cv_label in probs:
        probs[cv_label] = round(cv_confidence, 3)

    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "event_id": event_id,
        "device_id": safe_dev,
        "uptime_ms": uptime_ms,
        "timestamp": utc_now_iso(),
        "trigger_type": "serial_mon",
        "sensor_mode": sensor_mode,
        "distance_cm": distance_cm,
        "gps_fix": gps_fix,
        "lat": None,
        "lon": None,
        "location_source": "gps_neo6m" if gps_fix else "no_fix",
        "cam_ok": cam_ok,
        "cam_err": cam_err,
        "cv_label": cv_label,
        "cv_confidence": round(cv_confidence, 3),
        "cv_probs": probs,
        "vibrating": vibrating,
        "pwm_duty": pwm_duty,
        "haptic_pattern": haptic_pattern,
    }
    payload.update(extra_sensor)
    return payload


class SerialToEMQXBridge:
    """Membaca baris Serial Monitor ESP32 Main dan mem-publish ke EMQX MQTT."""

    def __init__(
        self,
        settings: Settings,
        serial_port: str | None = None,
        baudrate: int | None = None,
    ) -> None:
        self.settings = settings
        self.serial_port = serial_port or settings.serial_port
        self.baudrate = int(baudrate or settings.serial_baudrate)
        self._seq = 0

    def build_mqtt_client(self) -> mqtt.Client:
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"sic8-serial-bridge-{self.settings.device_id}-{int(time.time())}",
        )
        if self.settings.emqx_username:
            client.username_pw_set(self.settings.emqx_username, self.settings.emqx_password)
        if self.settings.emqx_use_tls:
            if self.settings.emqx_ca_cert:
                client.tls_set(ca_certs=self.settings.emqx_ca_cert)
            else:
                client.tls_set_context(ssl.create_default_context())

        status_topic = topic_status(self.settings.device_id)
        lwt_payload = json.dumps({"device_id": self.settings.device_id, "status": "offline"})
        client.will_set(status_topic, payload=lwt_payload, qos=1, retain=True)

        def on_connect(cli: mqtt.Client, userdata: Any, flags: Any, rc: Any, props: Any = None) -> None:
            logger.info(
                "Bridge terhubung ke EMQX %s:%s (rc=%s)",
                self.settings.emqx_host,
                self.settings.emqx_port,
                rc,
            )
            online_payload = json.dumps(
                {
                    "device_id": self.settings.device_id,
                    "status": "online",
                    "source": "serial_to_emqx",
                    "serial_port": self.serial_port,
                }
            )
            cli.publish(status_topic, payload=online_payload, qos=1, retain=True)

        client.on_connect = on_connect
        return client

    def run_forever(self) -> None:
        client = self.build_mqtt_client()
        logger.info(
            "Menghubungkan bridge ke EMQX %s:%s (TLS=%s)...",
            self.settings.emqx_host,
            self.settings.emqx_port,
            self.settings.emqx_use_tls,
        )
        client.connect(self.settings.emqx_host, self.settings.emqx_port, keepalive=45)
        client.loop_start()

        tel_topic = topic_telemetry(self.settings.device_id)
        try:
            while True:
                try:
                    with serial.Serial(self.serial_port, self.baudrate, timeout=1.0) as ser:
                        logger.info(
                            "Membaca Serial Monitor dari %s @ %d baud -> EMQX %s",
                            self.serial_port,
                            self.baudrate,
                            tel_topic,
                        )
                        while True:
                            raw_bytes = ser.readline()
                            if not raw_bytes:
                                continue
                            line = raw_bytes.decode("utf-8", errors="replace").strip()
                            if not line:
                                continue
                            self._seq += 1
                            payload = parse_esp32_serial_line(
                                line,
                                device_id=self.settings.device_id,
                                seq_hint=self._seq,
                            )
                            if payload is None:
                                continue
                            encoded = json.dumps(payload, ensure_ascii=False)
                            res = client.publish(tel_topic, payload=encoded, qos=0)
                            if res.rc == mqtt.MQTT_ERR_SUCCESS:
                                logger.info(
                                    "EMQX <- [%s] dist=%scm cv=%s vib=%s",
                                    payload["event_id"],
                                    payload.get("distance_cm"),
                                    payload.get("cv_label"),
                                    payload.get("vibrating"),
                                )
                            else:
                                logger.warning("Gagal publish ke EMQX (rc=%s)", res.rc)
                except serial.SerialException as exc:
                    logger.warning("Menunggu port serial %s (%s)...", self.serial_port, exc)
                    time.sleep(2.0)
        except KeyboardInterrupt:
            logger.info("Serial-to-EMQX bridge dihentikan oleh pengguna.")
        finally:
            client.loop_stop()
            client.disconnect()


def main() -> None:
    base_settings = load_settings()
    parser = argparse.ArgumentParser(description="Bridge Serial Monitor ESP32 Main ke EMQX MQTT.")
    parser.add_argument("--serial-port", default=base_settings.serial_port, help="COM port ESP32 Main (mis. COM8)")
    parser.add_argument("--baud", type=int, default=base_settings.serial_baudrate, help="Baudrate serial (default 115200)")
    parser.add_argument("--device-id", default=base_settings.device_id, help="Device ID (default belt-01)")
    parser.add_argument("--broker", default=base_settings.emqx_host, help="Host broker EMQX (mis. broker.emqx.io)")
    parser.add_argument("--port", type=int, default=base_settings.emqx_port, help="Port broker EMQX")
    parser.add_argument(
        "--tls",
        action=argparse.BooleanOptionalAction,
        default=base_settings.emqx_use_tls,
        help="Aktifkan/matikan TLS EMQX",
    )
    args = parser.parse_args()

    resolved = Settings(
        **{
            **base_settings.__dict__,
            "device_id": args.device_id,
            "emqx_host": args.broker,
            "emqx_port": args.port,
            "emqx_use_tls": bool(args.tls),
            "serial_port": args.serial_port,
            "serial_baudrate": int(args.baud),
        }
    )

    bridge = SerialToEMQXBridge(resolved, serial_port=args.serial_port, baudrate=args.baud)
    bridge.run_forever()


if __name__ == "__main__":
    main()
