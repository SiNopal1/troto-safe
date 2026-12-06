"""Pengujian pipeline ML Scikit-learn menggunakan fixture terisolasi di tmp_path."""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path

import pytest

from ml.src.risk_predictor import RiskPredictor
from ml.src.train_risk_model import load_and_clean_dataset, train_and_evaluate


def _write_isolated_test_csv(csv_path: Path, n_per_class: int = 60) -> None:
    """Membuat fixture pengujian sementara di pytest tmp_path (bukan di folder data/)."""
    rng = random.Random(42)
    headers = [
        "distance_cm",
        "approach_speed_cm_s",
        "prob_obstacle",
        "prob_tangan",
        "prob_tongkat",
        "prob_clear",
        "risk_label",
    ]
    rows: list[list[object]] = []

    for _ in range(n_per_class):
        # Kelas Aman
        rows.append([
            round(rng.uniform(185.0, 320.0), 1),
            round(rng.uniform(-5.0, 8.0), 2),
            round(rng.uniform(0.01, 0.08), 3),
            round(rng.uniform(0.02, 0.25), 3),
            round(rng.uniform(0.02, 0.25), 3),
            round(rng.uniform(0.55, 0.95), 3),
            "Aman",
        ])
        # Kelas Waspada
        rows.append([
            round(rng.uniform(85.0, 175.0), 1),
            round(rng.uniform(5.0, 22.0), 2),
            round(rng.uniform(0.65, 0.90), 3),
            round(rng.uniform(0.01, 0.12), 3),
            round(rng.uniform(0.01, 0.12), 3),
            round(rng.uniform(0.01, 0.15), 3),
            "Waspada",
        ])
        # Kelas Bahaya
        rows.append([
            round(rng.uniform(20.0, 78.0), 1),
            round(rng.uniform(20.0, 65.0), 2),
            round(rng.uniform(0.80, 0.98), 3),
            round(rng.uniform(0.0, 0.08), 3),
            round(rng.uniform(0.0, 0.08), 3),
            round(rng.uniform(0.0, 0.06), 3),
            "Bahaya",
        ])

    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        writer.writerows(rows)


def test_load_and_clean_enforces_minimum_rows_and_classes(tmp_path: Path) -> None:
    small_csv = tmp_path / "too_small.csv"
    _write_isolated_test_csv(small_csv, n_per_class=20)  # 60 baris (< 150)

    with pytest.raises(ValueError, match="minimal wajib"):
        load_and_clean_dataset(small_csv, min_rows=150, min_classes=3)


def test_train_evaluate_and_predict_roundtrip(tmp_path: Path) -> None:
    csv_path = tmp_path / "fixture_risk.csv"
    artifacts_dir = tmp_path / "artifacts"
    _write_isolated_test_csv(csv_path, n_per_class=60)  # 180 baris, 3 kelas

    df, report = load_and_clean_dataset(csv_path, min_rows=150, min_classes=3)
    assert report["cleaned_rows"] == 180

    metrics = train_and_evaluate(df, artifacts_dir=artifacts_dir, cleaning_report=report)
    assert (artifacts_dir / "risk_model.joblib").exists()
    assert (artifacts_dir / "metrics.json").exists()
    assert (artifacts_dir / "confusion_matrix.png").exists()

    loaded_metrics = json.loads((artifacts_dir / "metrics.json").read_text(encoding="utf-8"))
    for required_key in ("accuracy", "precision_macro", "recall_macro", "f1_macro", "confusion_matrix"):
        assert required_key in loaded_metrics
    assert loaded_metrics["accuracy"] >= 0.85

    predictor = RiskPredictor(model_path=artifacts_dir / "risk_model.joblib")
    assert predictor.is_ready is True
    pred = predictor.predict(
        {
            "distance_cm": 48.0,
            "approach_speed_cm_s": 42.0,
            "prob_obstacle": 0.94,
            "prob_tangan": 0.02,
            "prob_tongkat": 0.02,
            "prob_clear": 0.02,
        }
    )
    assert pred["risk_source"] == "sklearn_model"
    assert pred["risk_label"] in {"Aman", "Waspada", "Bahaya"}
    assert 0.0 <= pred["risk_confidence"] <= 1.0


def test_predictor_missing_model_reports_honestly(tmp_path: Path) -> None:
    predictor = RiskPredictor(model_path=tmp_path / "does_not_exist.joblib")
    assert predictor.is_ready is False
    pred = predictor.predict({"distance_cm": 50.0})
    assert pred["risk_source"] == "model_not_trained"
    assert pred["risk_label"] == "untrained"
