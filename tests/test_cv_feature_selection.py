"""Pengujian pipeline Feature Selection CV & ekspor header C++ ke ESP32-CAM."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from ml.src.train_cv_feature_selection import (
    FEATURE_NAMES,
    extract_cv_features_from_rgb32x24,
    run_feature_selection_and_export,
)


def _write_synthetic_yolo_split(dataset_dir: Path, split: str, n_per_class: int = 12) -> None:
    img_dir = dataset_dir / "images" / split
    lbl_dir = dataset_dir / "labels" / split
    img_dir.mkdir(parents=True, exist_ok=True)
    lbl_dir.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(100 if split == "train" else 200)
    for i in range(n_per_class):
        # Gambar obstacle bertekstur di tengah
        obs_img = np.full((120, 160, 3), 180, dtype=np.uint8)
        noise = rng.integers(0, 180, size=(60, 80, 3), dtype=np.uint8)
        obs_img[30:90, 40:120] = noise
        cv2.imwrite(str(img_dir / f"obs_{i}.jpg"), obs_img)
        (lbl_dir / f"obs_{i}.txt").write_text("0 0.5 0.5 0.5 0.5\n", encoding="utf-8")

        # Gambar clear seragam
        clr_img = np.full((120, 160, 3), int(rng.integers(140, 210)), dtype=np.uint8)
        cv2.imwrite(str(img_dir / f"clr_{i}.jpg"), clr_img)
        (lbl_dir / f"clr_{i}.txt").write_text("", encoding="utf-8")


def test_extract_cv_features_and_export_roundtrip(tmp_path: Path) -> None:
    sample_rgb = np.zeros((24, 32, 3), dtype=np.uint8)
    sample_rgb[6:18, 8:24] = [200, 120, 60]
    feats = extract_cv_features_from_rgb32x24(sample_rgb)
    assert feats.shape == (len(FEATURE_NAMES),)
    assert np.all(np.isfinite(feats))

    ds_dir = tmp_path / "dataset"
    for split in ("train", "val", "test"):
        _write_synthetic_yolo_split(ds_dir, split, n_per_class=10)

    art_dir = tmp_path / "artifacts"
    hdr_path = tmp_path / "obstacle_cv_model.h"
    report = run_feature_selection_and_export(
        dataset_dir=ds_dir,
        artifacts_dir=art_dir,
        header_path=hdr_path,
        top_k=16,
    )

    assert len(report["selected_features"]) == 16
    assert report["metrics"]["accuracy"] >= 0.80
    assert (art_dir / "cv_feature_selection_report.json").exists()
    hdr_text = hdr_path.read_text(encoding="utf-8")
    assert "predictObstacleForest" in hdr_text
    assert "CV_MODEL_NUM_TREES = 24" in hdr_text


def test_generated_samsung_model_header_and_report_exist() -> None:
    hdr = Path("firmware/esp32_cam/obstacle_cv_model.h")
    rpt = Path("ml/artifacts/cv_feature_selection_report.json")
    assert hdr.exists()
    assert rpt.exists()
    data = json.loads(rpt.read_text(encoding="utf-8"))
    assert len(data["selected_features"]) == 16
    assert data["metrics"]["test_samples"] > 0
