"""
Offline CPU Face Detection & Recognition Pipeline (`archive/face_recognition.py`).

Uses bundled OpenCV Zoo ONNX models (`cv2.FaceDetectorYN` YuNet + `cv2.FaceRecognizerSF` SFace)
running 100% locally offline with zero demographic inference and zero automatic naming.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings

from .models import DetectedFaceRecord, MediaResource


_YUNET_DETECTOR: Any = None
_SFACE_RECOGNIZER: Any = None


def face_models_paths() -> Tuple[Path, Path]:
    base = Path(
        getattr(
            settings,
            "ARCHIVE_FACE_MODELS_DIR",
            Path(settings.BASE_DIR) / "data" / "models" / "face",
        )
    )
    return (
        base / "face_detection_yunet_2023mar.onnx",
        base / "face_recognition_sface_2021dec.onnx",
    )


def face_models_ready() -> bool:
    yunet, sface = face_models_paths()
    return (
        yunet.is_file()
        and sface.is_file()
        and yunet.stat().st_size > 10000
        and sface.stat().st_size > 100000
    )


def _get_opencv_face_engines() -> Tuple[Any, Any]:
    global _YUNET_DETECTOR, _SFACE_RECOGNIZER
    if _YUNET_DETECTOR is not None and _SFACE_RECOGNIZER is not None:
        return _YUNET_DETECTOR, _SFACE_RECOGNIZER
    if not face_models_ready():
        return None, None
    import cv2

    yunet, sface = face_models_paths()
    _YUNET_DETECTOR = cv2.FaceDetectorYN.create(
        str(yunet),
        "",
        (320, 320),
        0.58,
        0.3,
        5000,
    )
    _SFACE_RECOGNIZER = cv2.FaceRecognizerSF.create(str(sface), "")
    return _YUNET_DETECTOR, _SFACE_RECOGNIZER


def _read_bgr_image(file_path: str) -> Any:
    import cv2
    import numpy as np

    img = cv2.imread(file_path)
    if img is not None:
        return img
    from PIL import Image

    with Image.open(file_path) as im:
        rgb = im.convert("RGB")
        return cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2BGR)


def _normalize_vec(vec: List[float]) -> List[float]:
    import numpy as np

    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-8:
        return []
    return [round(float(x), 6) for x in (arr / norm).tolist()]


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    import numpy as np

    a = np.asarray(vec_a, dtype=np.float32)
    b = np.asarray(vec_b, dtype=np.float32)
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na <= 1e-8 or nb <= 1e-8:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def _sort_faces_reading_order(faces: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not faces:
        return []
    heights = sorted(f["bbox"]["h"] for f in faces)
    med_h = heights[len(heights) // 2] if heights else 8.0
    row_tol = max(4.0, med_h * 0.65)
    by_y = sorted(faces, key=lambda f: f["bbox"]["y"])
    rows: List[Tuple[float, List[Dict[str, Any]]]] = []
    for f in by_y:
        cy = f["bbox"]["y"] + f["bbox"]["h"] / 2.0
        placed = False
        for idx, (ry, items) in enumerate(rows):
            if abs(cy - ry) <= row_tol:
                items.append(f)
                rows[idx] = ((ry + cy) / 2.0, items)
                placed = True
                break
        if not placed:
            rows.append((cy, [f]))
    ordered: List[Dict[str, Any]] = []
    for _, items in rows:
        items.sort(key=lambda f: f["bbox"]["x"])
        ordered.extend(items)
    return ordered


def _bbox_iou(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    ax1, ay1 = float(a.get("x", 0)), float(a.get("y", 0))
    ax2, ay2 = ax1 + float(a.get("w", 0)), ay1 + float(a.get("h", 0))
    bx1, by1 = float(b.get("x", 0)), float(b.get("y", 0))
    bx2, by2 = bx1 + float(b.get("w", 0)), by1 + float(b.get("h", 0))
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    denom = area_a + area_b - inter
    return inter / denom if denom > 0 else 0.0


def detect_and_embed_faces(file_path: str) -> List[Dict[str, Any]]:
    """
    Runs offline YuNet face detection + SFace 128-D embedding extraction on `file_path`.
    Returns normalized percentage bounding boxes & L2-normalized embeddings sorted top->bottom, left->right.
    """
    import cv2

    det, rec = _get_opencv_face_engines()
    if det is None or rec is None:
        raise RuntimeError("Face ONNX models missing in data/models/face/.")

    img = _read_bgr_image(file_path)
    if img is None:
        raise RuntimeError("Could not decode photograph image.")

    h, w = img.shape[:2]
    max_dim = max(h, w)
    det_img = img
    if max_dim > 1600:
        scale = 1600.0 / max_dim
        det_img = cv2.resize(img, (max(64, int(w * scale)), max(64, int(h * scale))))
    elif max_dim < 320:
        scale = 480.0 / max_dim
        det_img = cv2.resize(img, (max(64, int(w * scale)), max(64, int(h * scale))))

    dh, dw = det_img.shape[:2]
    det.setInputSize((dw, dh))
    _, raw_faces = det.detect(det_img)
    if raw_faces is None or len(raw_faces) == 0:
        return []

    detected: List[Dict[str, Any]] = []
    for face_row in raw_faces:
        fx, fy, fw, fh = [float(v) for v in face_row[:4]]
        if fw < 8 or fh < 8:
            continue
        aligned = rec.alignCrop(det_img, face_row)
        feat = rec.feature(aligned)
        emb = _normalize_vec(feat.flatten().tolist())
        x_pct = round(max(0.0, min(100.0, (fx / dw) * 100.0)), 2)
        y_pct = round(max(0.0, min(100.0, (fy / dh) * 100.0)), 2)
        w_pct = round(max(0.5, min(100.0 - x_pct, (fw / dw) * 100.0)), 2)
        h_pct = round(max(0.5, min(100.0 - y_pct, (fh / dh) * 100.0)), 2)
        detected.append(
            {
                "bbox": {"x": x_pct, "y": y_pct, "w": w_pct, "h": h_pct},
                "embedding": emb,
            }
        )

    return _sort_faces_reading_order(detected)


def match_and_store_faces(
    photo: MediaResource,
    detections: List[Dict[str, Any]],
    similarity_threshold: float = 0.38,
    job_id: str = "",
) -> List[DetectedFaceRecord]:
    """
    Matches detected embeddings ONLY against human-confirmed `DetectedFaceRecord`s
    (never auto-confirming identities) and groups unmatched faces anonymously.
    Preserves previously confirmed faces at matching positions on re-scan.
    """
    existing_confirmed = list(
        DetectedFaceRecord.objects.filter(
            photo_id=photo.resource_id, status=DetectedFaceRecord.STATUS_CONFIRMED
        )
    )
    # Remove old unconfirmed records on re-scan so boxes stay clean without duplicates
    DetectedFaceRecord.objects.filter(photo_id=photo.resource_id).exclude(
        status=DetectedFaceRecord.STATUS_CONFIRMED
    ).delete()

    known_confirmed = list(
        DetectedFaceRecord.objects.filter(status=DetectedFaceRecord.STATUS_CONFIRMED)
        .exclude(confirmed_name="")
    )
    existing_clustered = list(
        DetectedFaceRecord.objects.exclude(cluster_label="").exclude(photo_id=photo.resource_id)
    )

    # Track highest cluster number globally to assign sequential Cluster-XX labels
    max_cluster_num = 0
    for rec in existing_clustered:
        if rec.cluster_label.startswith("Cluster-"):
            try:
                max_cluster_num = max(max_cluster_num, int(rec.cluster_label.split("-")[1]))
            except Exception:
                pass

    results: List[DetectedFaceRecord] = []
    # Match or create per detection
    next_index = 1
    used_confirmed_ids = set()

    for det in detections:
        bbox = det["bbox"]
        emb = det["embedding"]

        # Skip overwriting if this face overlaps a previously human-confirmed face box
        matched_local: Optional[DetectedFaceRecord] = None
        for ex in existing_confirmed:
            if ex.face_id not in used_confirmed_ids and _bbox_iou(ex.bbox or {}, bbox) >= 0.45:
                matched_local = ex
                used_confirmed_ids.add(ex.face_id)
                break
        if matched_local is not None:
            matched_local.face_index = next_index
            matched_local.bbox = bbox
            if not matched_local.embedding and emb:
                matched_local.embedding = emb
            matched_local.save(update_fields=["face_index", "bbox", "embedding", "updated_at"])
            results.append(matched_local)
            next_index += 1
            continue

        best_name = ""
        best_sim = 0.0
        for known in known_confirmed:
            sim = cosine_similarity(emb, known.embedding or [])
            if sim > best_sim:
                best_sim = sim
                best_name = known.confirmed_name

        suggested_name = best_name if best_sim >= similarity_threshold else ""

        # Assign anonymous similarity cluster label for grouping suggestions
        cluster_label = ""
        best_c_sim = 0.0
        for cl in existing_clustered:
            sim = cosine_similarity(emb, cl.embedding or [])
            if sim > best_c_sim:
                best_c_sim = sim
                cluster_label = cl.cluster_label
        if best_c_sim < similarity_threshold or not cluster_label:
            max_cluster_num += 1
            cluster_label = f"Cluster-{max_cluster_num:02d}"

        record = DetectedFaceRecord.objects.create(
            face_id=f"FACE-{uuid.uuid4().hex[:8].upper()}",
            photo_id=photo.resource_id,
            job_id=job_id,
            face_index=next_index,
            bbox=bbox,
            embedding=emb,
            cluster_label=cluster_label,
            suggested_name=suggested_name,
            similarity=round(best_sim, 4),
            status=DetectedFaceRecord.STATUS_PENDING,
        )
        results.append(record)
        next_index += 1

    # Also keep any confirmed face that didn't align with a new detection (e.g. partial crop)
    for ex in existing_confirmed:
        if ex.face_id not in used_confirmed_ids:
            results.append(ex)

    results.sort(key=lambda r: (r.face_index, r.id))
    return results
