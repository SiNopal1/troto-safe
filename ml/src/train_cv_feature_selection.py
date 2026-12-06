"""
Feature Selection & Pelatihan Model CV Ringan untuk ESP32-CAM
=============================================================
Melakukan ekstraksi 32 fitur Computer Vision dari dataset gambar nyata di
D:\\06_Kompe\\samsung\\dataset, menjalankan Feature Selection (Mutual Information +
ANOVA F-Score + Random Forest Importance) untuk memilih Top-16 fitur terbaik,
melatih RandomForestClassifier ringkas, mengevaluasi pada test split, dan
mengekspor model C++ siap pakai ke firmware/esp32_cam/obstacle_cv_model.h.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_selection import SelectKBest, f_classif, mutual_info_classif
from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score, roc_auc_score

DEFAULT_DATASET_DIR = Path(r"D:\06_Kompe\samsung\dataset")
DEFAULT_ARTIFACTS_DIR = Path("ml/artifacts")
DEFAULT_HEADER_PATH = Path("firmware/esp32_cam/obstacle_cv_model.h")

FEATURE_NAMES: list[str] = [
    "center_mean_luma",
    "center_std_luma",
    "border_mean_luma",
    "border_std_luma",
    "center_border_luma_diff",
    "center_edge_mean",
    "center_edge_max",
    "center_edge_density",
    "border_edge_mean",
    "center_border_edge_ratio",
    "horiz_edge_mean",
    "vert_edge_mean",
    "hv_edge_ratio",
    "laplacian_var_center",
    "center_r_mean",
    "center_g_mean",
    "center_b_mean",
    "center_r_std",
    "center_g_std",
    "center_b_std",
    "center_sat_mean",
    "center_sat_std",
    "skin_pixel_ratio",
    "dark_lower_ratio",
    "bright_ratio",
    "quad_tl_edge",
    "quad_tr_edge",
    "quad_bl_edge",
    "quad_br_edge",
    "band_top_luma",
    "band_mid_luma",
    "band_bot_luma",
]


def extract_cv_features_from_rgb32x24(rgb_32x24: np.ndarray) -> np.ndarray:
    """
    Mengekstrak 32 fitur CV dari citra RGB uint8 berukuran (24, 32, 3).
    Rumus dibuat identik agar dapat dijalankan persis sama dalam C++ di ESP32-CAM.
    """
    if rgb_32x24.shape != (24, 32, 3):
        rgb = cv2.resize(rgb_32x24, (32, 24), interpolation=cv2.INTER_AREA)
    else:
        rgb = rgb_32x24

    r = rgb[:, :, 0].astype(np.float32)
    g = rgb[:, :, 1].astype(np.float32)
    b = rgb[:, :, 2].astype(np.float32)
    luma = 0.299 * r + 0.587 * g + 0.114 * b

    # Gradien horizontal & vertikal sederhana (identik dengan loop integer/float C++)
    dx = np.zeros_like(luma)
    dy = np.zeros_like(luma)
    dx[:, 1:] = np.abs(luma[:, 1:] - luma[:, :-1])
    dy[1:, :] = np.abs(luma[1:, :] - luma[:-1, :])
    edge = dx + dy

    # Mask center ROI: y in [6..17], x in [8..23] (12x16 = 192 piksel)
    c_mask = np.zeros((24, 32), dtype=bool)
    c_mask[6:18, 8:24] = True
    b_mask = ~c_mask

    c_luma = luma[c_mask]
    b_luma = luma[b_mask]
    c_edge = edge[c_mask]
    b_edge = edge[b_mask]

    center_mean_luma = float(np.mean(c_luma))
    center_std_luma = float(np.std(c_luma))
    border_mean_luma = float(np.mean(b_luma))
    border_std_luma = float(np.std(b_luma))
    center_border_luma_diff = abs(center_mean_luma - border_mean_luma)

    center_edge_mean = float(np.mean(c_edge))
    center_edge_max = float(np.max(c_edge))
    center_edge_density = float(np.mean(c_edge > 28.0))
    border_edge_mean = float(np.mean(b_edge))
    center_border_edge_ratio = center_edge_mean / (border_edge_mean + 1.0)

    horiz_edge_mean = float(np.mean(dy[c_mask]))
    vert_edge_mean = float(np.mean(dx[c_mask]))
    hv_edge_ratio = horiz_edge_mean / (vert_edge_mean + 1.0)

    # Laplacian 4-tetangga pada center ROI
    lap_vals = (
        4.0 * luma[6:18, 8:24]
        - luma[5:17, 8:24]
        - luma[7:19, 8:24]
        - luma[6:18, 7:23]
        - luma[6:18, 9:25]
    )
    laplacian_var_center = float(np.var(lap_vals))

    cr = r[c_mask]
    cg = g[c_mask]
    cb = b[c_mask]
    center_r_mean = float(np.mean(cr))
    center_g_mean = float(np.mean(cg))
    center_b_mean = float(np.mean(cb))
    center_r_std = float(np.std(cr))
    center_g_std = float(np.std(cg))
    center_b_std = float(np.std(cb))

    c_max = np.maximum(np.maximum(cr, cg), cb)
    c_min = np.minimum(np.minimum(cr, cg), cb)
    sat = (c_max - c_min) / (c_max + 1.0)
    center_sat_mean = float(np.mean(sat))
    center_sat_std = float(np.std(sat))

    skin = (cr > 95.0) & (cg > 40.0) & (cb > 20.0) & (cr > cg) & (cr > cb) & (np.abs(cr - cg) > 15.0)
    skin_pixel_ratio = float(np.mean(skin))

    dark_lower_ratio = float(np.mean(luma[12:24, :] < 55.0))
    bright_ratio = float(np.mean(luma > 200.0))

    quad_tl_edge = float(np.mean(edge[0:12, 0:16]))
    quad_tr_edge = float(np.mean(edge[0:12, 16:32]))
    quad_bl_edge = float(np.mean(edge[12:24, 0:16]))
    quad_br_edge = float(np.mean(edge[12:24, 16:32]))

    band_top_luma = float(np.mean(luma[0:8, :]))
    band_mid_luma = float(np.mean(luma[8:16, :]))
    band_bot_luma = float(np.mean(luma[16:24, :]))

    return np.array(
        [
            center_mean_luma,
            center_std_luma,
            border_mean_luma,
            border_std_luma,
            center_border_luma_diff,
            center_edge_mean,
            center_edge_max,
            center_edge_density,
            border_edge_mean,
            center_border_edge_ratio,
            horiz_edge_mean,
            vert_edge_mean,
            hv_edge_ratio,
            laplacian_var_center,
            center_r_mean,
            center_g_mean,
            center_b_mean,
            center_r_std,
            center_g_std,
            center_b_std,
            center_sat_mean,
            center_sat_std,
            skin_pixel_ratio,
            dark_lower_ratio,
            bright_ratio,
            quad_tl_edge,
            quad_tr_edge,
            quad_bl_edge,
            quad_br_edge,
            band_top_luma,
            band_mid_luma,
            band_bot_luma,
        ],
        dtype=np.float32,
    )


def _iou_box(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = float((ix2 - ix1) * (iy2 - iy1))
    area_a = float(max(1, (ax2 - ax1) * (ay2 - ay1)))
    return inter / area_a


def build_split_samples(
    dataset_dir: Path,
    split: str,
    max_bg_per_image: int = 3,
    rng_seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Membangun sampel citra berlabel (1 = obstacle dekat di ROI, 0 = clear/non-obstacle)
    dari gambar & anotasi YOLO di dataset_dir/images/{split} dan labels/{split}.
    """
    rng = np.random.default_rng(rng_seed)
    img_dir = dataset_dir / "images" / split
    lbl_dir = dataset_dir / "labels" / split

    xs: list[np.ndarray] = []
    ys: list[int] = []

    for img_path in sorted(img_dir.glob("*.jpg")):
        bgr = cv2.imread(str(img_path))
        if bgr is None:
            continue
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]

        lbl_path = lbl_dir / f"{img_path.stem}.txt"
        lines = [ln.strip() for ln in lbl_path.read_text(encoding="utf-8").splitlines() if ln.strip()] if lbl_path.exists() else []

        obs_boxes: list[tuple[int, int, int, int]] = []
        non_obs_boxes: list[tuple[int, int, int, int]] = []
        for ln in lines:
            parts = ln.split()
            if len(parts) < 5:
                continue
            cid = int(float(parts[0]))
            xc, yc, bw, bh = float(parts[1]) * w, float(parts[2]) * h, float(parts[3]) * w, float(parts[4]) * h
            x1 = max(0, int(xc - 0.5 * bw))
            y1 = max(0, int(yc - 0.5 * bh))
            x2 = min(w, int(xc + 0.5 * bw))
            y2 = min(h, int(yc + 0.5 * bh))
            if x2 - x1 < 24 or y2 - y1 < 24:
                continue
            if cid == 0:
                obs_boxes.append((x1, y1, x2, y2))
            else:
                non_obs_boxes.append((x1, y1, x2, y2))

        if not lines:
            # Gambar clear penuh + 2 crop berbeda skala
            small = cv2.resize(rgb, (32, 24), interpolation=cv2.INTER_AREA)
            xs.append(extract_cv_features_from_rgb32x24(small))
            ys.append(0)
            for _ in range(2):
                cw = max(64, int(w * rng.uniform(0.45, 0.75)))
                ch = max(48, int(h * rng.uniform(0.45, 0.75)))
                cx1 = int(rng.integers(0, max(1, w - cw)))
                cy1 = int(rng.integers(0, max(1, h - ch)))
                crop = cv2.resize(rgb[cy1 : cy1 + ch, cx1 : cx1 + cw], (32, 24), interpolation=cv2.INTER_AREA)
                xs.append(extract_cv_features_from_rgb32x24(crop))
                ys.append(0)
            continue

        # Sampel positif: frame dengan obstacle di tengah pandangan (crop sekitar bbox obstacle)
        for (x1, y1, x2, y2) in obs_boxes[:5]:
            bw_box = x2 - x1
            bh_box = y2 - y1
            pad_x = int(0.35 * bw_box)
            pad_y = int(0.35 * bh_box)
            px1 = max(0, x1 - pad_x)
            py1 = max(0, y1 - pad_y)
            px2 = min(w, x2 + pad_x)
            py2 = min(h, y2 + pad_y)
            crop = cv2.resize(rgb[py1:py2, px1:px2], (32, 24), interpolation=cv2.INTER_AREA)
            xs.append(extract_cv_features_from_rgb32x24(crop))
            ys.append(1)

        # Juga masukkan full frame bila ada obstacle besar (mengisi >= 12% area frame)
        has_large_obs = any(((x2 - x1) * (y2 - y1)) / float(w * h) >= 0.12 for (x1, y1, x2, y2) in obs_boxes)
        if has_large_obs:
            full_small = cv2.resize(rgb, (32, 24), interpolation=cv2.INTER_AREA)
            xs.append(extract_cv_features_from_rgb32x24(full_small))
            ys.append(1)

        # Sampel negatif tambahan dari area bebas obstacle (IoU terhadap obstacle < 0.05)
        bg_added = 0
        for (x1, y1, x2, y2) in non_obs_boxes:
            if all(_iou_box((x1, y1, x2, y2), ob) < 0.05 for ob in obs_boxes):
                crop = cv2.resize(rgb[y1:y2, x1:x2], (32, 24), interpolation=cv2.INTER_AREA)
                xs.append(extract_cv_features_from_rgb32x24(crop))
                ys.append(0)
                bg_added += 1

        for _ in range(18):
            if bg_added >= max_bg_per_image:
                break
            cw = max(64, int(w * rng.uniform(0.25, 0.45)))
            ch = max(48, int(h * rng.uniform(0.25, 0.45)))
            cx1 = int(rng.integers(0, max(1, w - cw)))
            cy1 = int(rng.integers(0, max(1, h - ch)))
            cand = (cx1, cy1, cx1 + cw, cy1 + ch)
            if all(_iou_box(cand, ob) < 0.05 for ob in obs_boxes):
                crop = cv2.resize(rgb[cy1 : cy1 + ch, cx1 : cx1 + cw], (32, 24), interpolation=cv2.INTER_AREA)
                xs.append(extract_cv_features_from_rgb32x24(crop))
                ys.append(0)
                bg_added += 1

    return np.vstack(xs), np.array(ys, dtype=np.int32)


def export_forest_to_cpp(
    forest: RandomForestClassifier,
    selected_indices: list[int],
    selected_names: list[str],
    metrics: dict[str, Any],
    header_path: Path,
) -> None:
    """Mengekspor RandomForestClassifier menjadi berkas header C++ bebas alokasi heap."""
    tree_offsets: list[int] = []
    tree_lengths: list[int] = []
    feat_idx_arr: list[int] = []
    thresh_arr: list[float] = []
    left_arr: list[int] = []
    right_arr: list[int] = []
    prob_arr: list[float] = []

    for est in forest.estimators_:
        t = est.tree_
        offset = len(feat_idx_arr)
        n_nodes = int(t.node_count)
        tree_offsets.append(offset)
        tree_lengths.append(n_nodes)
        for node_id in range(n_nodes):
            f_local = int(t.feature[node_id])
            if f_local >= 0:
                feat_idx_arr.append(int(selected_indices[f_local]))
                thresh_arr.append(float(t.threshold[node_id]))
                left_arr.append(int(t.children_left[node_id]))
                right_arr.append(int(t.children_right[node_id]))
            else:
                feat_idx_arr.append(-1)
                thresh_arr.append(0.0)
                left_arr.append(-1)
                right_arr.append(-1)
            counts = t.value[node_id][0]
            total = float(np.sum(counts))
            prob_obs = float(counts[1] / total) if (total > 0.0 and len(counts) > 1) else 0.0
            prob_arr.append(prob_obs)

    def _fmt_ints(vals: list[int], per_line: int = 16) -> str:
        chunks = [", ".join(str(v) for v in vals[i : i + per_line]) for i in range(0, len(vals), per_line)]
        return ",\n  ".join(chunks)

    def _fmt_floats(vals: list[float], per_line: int = 10) -> str:
        chunks = [", ".join(f"{v:.5f}f" for v in vals[i : i + per_line]) for i in range(0, len(vals), per_line)]
        return ",\n  ".join(chunks)

    selected_comment = "\n".join(
        f" *   [{rank:02d}] idx={idx:02d} -> {name}" for rank, (idx, name) in enumerate(zip(selected_indices, selected_names))
    )

    header_text = f"""#pragma once
/*
 * Model Computer Vision Onboard ESP32-CAM (Generated from D:\\06_Kompe\\samsung)
 * ============================================================================
 * Feature Selection : Mutual Information + ANOVA F-Score + Random Forest
 * Total Kandidat    : {len(FEATURE_NAMES)} fitur CV
 * Fitur Terpilih    : {len(selected_indices)} fitur terbaik:
{selected_comment}
 *
 * Evaluasi Test Split:
 *   Accuracy  : {metrics['accuracy']:.4f}
 *   Precision : {metrics['precision']:.4f}
 *   Recall    : {metrics['recall']:.4f}
 *   F1-Score  : {metrics['f1']:.4f}
 *   ROC-AUC   : {metrics['roc_auc']:.4f}
 */

#include <stdint.h>
#include <stddef.h>

constexpr int CV_MODEL_NUM_ALL_FEATURES = {len(FEATURE_NAMES)};
constexpr int CV_MODEL_NUM_SELECTED = {len(selected_indices)};
constexpr int CV_MODEL_NUM_TREES = {len(tree_offsets)};
constexpr int CV_MODEL_TOTAL_NODES = {len(feat_idx_arr)};

static const int16_t CV_TREE_OFFSETS[CV_MODEL_NUM_TREES] = {{
  {_fmt_ints(tree_offsets)}
}};

static const int16_t CV_NODE_FEAT[CV_MODEL_TOTAL_NODES] = {{
  {_fmt_ints(feat_idx_arr)}
}};

static const float CV_NODE_THRESH[CV_MODEL_TOTAL_NODES] = {{
  {_fmt_floats(thresh_arr)}
}};

static const int16_t CV_NODE_LEFT[CV_MODEL_TOTAL_NODES] = {{
  {_fmt_ints(left_arr)}
}};

static const int16_t CV_NODE_RIGHT[CV_MODEL_TOTAL_NODES] = {{
  {_fmt_ints(right_arr)}
}};

static const float CV_NODE_PROB_OBS[CV_MODEL_TOTAL_NODES] = {{
  {_fmt_floats(prob_arr)}
}};

inline float predictObstacleForest(const float allFeatures[CV_MODEL_NUM_ALL_FEATURES]) {{
  float sumProb = 0.0f;
  for (int t = 0; t < CV_MODEL_NUM_TREES; t++) {{
    int base = CV_TREE_OFFSETS[t];
    int node = 0;
    while (true) {{
      int16_t fIdx = CV_NODE_FEAT[base + node];
      if (fIdx < 0) {{
        sumProb += CV_NODE_PROB_OBS[base + node];
        break;
      }}
      if (allFeatures[fIdx] <= CV_NODE_THRESH[base + node]) {{
        node = CV_NODE_LEFT[base + node];
      }} else {{
        node = CV_NODE_RIGHT[base + node];
      }}
    }}
  }}
  return sumProb / static_cast<float>(CV_MODEL_NUM_TREES);
}}
"""
    header_path.parent.mkdir(parents=True, exist_ok=True)
    header_path.write_text(header_text, encoding="utf-8")


def run_feature_selection_and_export(
    dataset_dir: Path = DEFAULT_DATASET_DIR,
    artifacts_dir: Path = DEFAULT_ARTIFACTS_DIR,
    header_path: Path = DEFAULT_HEADER_PATH,
    top_k: int = 16,
) -> dict[str, Any]:
    """Menjalankan pipeline lengkap Feature Selection -> Training -> Evaluasi -> C++ Header."""
    x_train, y_train = build_split_samples(dataset_dir, "train", max_bg_per_image=3, rng_seed=42)
    x_val, y_val = build_split_samples(dataset_dir, "val", max_bg_per_image=3, rng_seed=43)
    x_test, y_test = build_split_samples(dataset_dir, "test", max_bg_per_image=3, rng_seed=44)

    # 1. Hitung 3 metrik Feature Selection pada split train
    mi_scores = mutual_info_classif(x_train, y_train, random_state=42)
    f_selector = SelectKBest(score_func=f_classif, k="all")
    f_selector.fit(x_train, y_train)
    f_scores = np.nan_to_num(f_selector.scores_, nan=0.0, posinf=0.0, neginf=0.0)

    rf_ranker = RandomForestClassifier(
        n_estimators=60,
        max_depth=7,
        class_weight="balanced",
        random_state=42,
        n_jobs=-1,
    )
    rf_ranker.fit(x_train, y_train)
    rf_imp = rf_ranker.feature_importances_

    def _norm(arr: np.ndarray) -> np.ndarray:
        mx = float(np.max(arr))
        return arr / mx if mx > 1e-9 else arr

    combined = (_norm(mi_scores) + _norm(f_scores) + _norm(rf_imp)) / 3.0
    ranked_order = np.argsort(-combined)
    selected_indices = sorted(int(i) for i in ranked_order[:top_k])
    selected_names = [FEATURE_NAMES[i] for i in selected_indices]

    # 2. Latih RandomForest ringkas khusus fitur terpilih (train + val untuk generalisasi terbaik, test murni hold-out)
    x_train_full = np.vstack([x_train[:, selected_indices], x_val[:, selected_indices]])
    y_train_full = np.concatenate([y_train, y_val])

    compact_forest = RandomForestClassifier(
        n_estimators=24,
        max_depth=6,
        min_samples_leaf=4,
        class_weight="balanced",
        random_state=42,
        n_jobs=-1,
    )
    compact_forest.fit(x_train_full, y_train_full)

    probs_test = compact_forest.predict_proba(x_test[:, selected_indices])[:, 1]
    preds_test = (probs_test >= 0.55).astype(np.int32)

    metrics = {
        "train_samples": int(len(y_train)),
        "val_samples": int(len(y_val)),
        "test_samples": int(len(y_test)),
        "test_obstacle_samples": int(np.sum(y_test == 1)),
        "test_clear_samples": int(np.sum(y_test == 0)),
        "top_k": int(top_k),
        "accuracy": float(accuracy_score(y_test, preds_test)),
        "precision": float(precision_score(y_test, preds_test, zero_division=0)),
        "recall": float(recall_score(y_test, preds_test, zero_division=0)),
        "f1": float(f1_score(y_test, preds_test, zero_division=0)),
        "roc_auc": float(roc_auc_score(y_test, probs_test)),
    }

    ranking_rows = []
    for rank_idx, f_idx in enumerate(ranked_order, start=1):
        ranking_rows.append(
            {
                "rank": rank_idx,
                "index": int(f_idx),
                "feature": FEATURE_NAMES[int(f_idx)],
                "selected": int(f_idx) in selected_indices,
                "combined_score": round(float(combined[int(f_idx)]), 4),
                "mutual_info": round(float(mi_scores[int(f_idx)]), 4),
                "anova_f": round(float(f_scores[int(f_idx)]), 2),
                "rf_importance": round(float(rf_imp[int(f_idx)]), 4),
            }
        )

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "dataset_dir": str(dataset_dir),
        "selected_indices": selected_indices,
        "selected_features": selected_names,
        "metrics": metrics,
        "feature_ranking": ranking_rows,
    }
    (artifacts_dir / "cv_feature_selection_report.json").write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    export_forest_to_cpp(compact_forest, selected_indices, selected_names, metrics, header_path)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Feature selection CV & export C++ ke ESP32-CAM.")
    parser.add_argument("--dataset-dir", type=Path, default=DEFAULT_DATASET_DIR)
    parser.add_argument("--artifacts-dir", type=Path, default=DEFAULT_ARTIFACTS_DIR)
    parser.add_argument("--header-path", type=Path, default=DEFAULT_HEADER_PATH)
    parser.add_argument("--top-k", type=int, default=16)
    args = parser.parse_args()

    report = run_feature_selection_and_export(
        dataset_dir=args.dataset_dir,
        artifacts_dir=args.artifacts_dir,
        header_path=args.header_path,
        top_k=args.top_k,
    )
    print(json.dumps(report["metrics"], indent=2))
    print("Top selected features:", report["selected_features"])
    print(f"Exported C++ header to: {args.header_path}")


if __name__ == "__main__":
    main()
