"""
Offline Archival Photo Enhancement & Restoration Engine (`archive/photo_enhance.py`).
Uses local Pillow + OpenCV + NumPy with zero external calls or model downloads.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from django.conf import settings


PRESET_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "archival_restore": {
        "brightness": 1.05,
        "contrast": 1.18,
        "sharpness": 1.35,
        "color": 1.08,
        "denoise": 25,
        "autoContrast": True,
        "grayscale": False,
        "upscale": 1,
    },
    "clarity": {
        "brightness": 1.0,
        "contrast": 1.15,
        "sharpness": 1.6,
        "color": 1.05,
        "denoise": 0,
        "autoContrast": False,
        "grayscale": False,
        "upscale": 1,
    },
    "fade_repair": {
        "brightness": 1.06,
        "contrast": 1.25,
        "sharpness": 1.15,
        "color": 1.22,
        "denoise": 15,
        "autoContrast": True,
        "grayscale": False,
        "upscale": 1,
    },
    "upscale_2x": {
        "brightness": 1.02,
        "contrast": 1.1,
        "sharpness": 1.35,
        "color": 1.0,
        "denoise": 20,
        "autoContrast": False,
        "grayscale": False,
        "upscale": 2,
    },
    "bw_crisp": {
        "brightness": 1.04,
        "contrast": 1.24,
        "sharpness": 1.4,
        "color": 0.0,
        "denoise": 20,
        "autoContrast": True,
        "grayscale": True,
        "upscale": 1,
    },
}


def resolve_local_photo_path(image_url: str) -> Optional[Path]:
    raw = (image_url or "").strip()
    if raw.startswith("/uploads/"):
        rel = raw[len("/uploads/") :]
        base = Path(
            getattr(settings, "ARCHIVE_UPLOADS_DIR", Path(settings.BASE_DIR) / "data" / "uploads")
        ).resolve()
        target = (base / rel).resolve()
        if target.is_relative_to(base) and target.is_file():
            return target
    if raw.startswith("/src/assets/"):
        rel = raw[len("/src/assets/") :]
        base = (Path(settings.BASE_DIR) / "src" / "assets").resolve()
        target = (base / rel).resolve()
        if target.is_relative_to(base) and target.is_file():
            return target
    return None


def _clamp_float(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def enhance_photo_file(file_path: Path, options: Dict[str, Any]) -> Tuple[bytes, str, Dict[str, Any]]:
    """
    Applies offline Pillow + OpenCV enhancements to `file_path`.
    Returns `(encoded_bytes, file_ext, metadata_dict)`.
    """
    from PIL import Image, ImageEnhance, ImageOps

    preset = str(options.get("preset", "")).strip()
    merged: Dict[str, Any] = dict(PRESET_DEFAULTS.get(preset, {}))
    for key in ("brightness", "contrast", "sharpness", "color", "denoise", "autoContrast", "grayscale", "upscale"):
        if key in options:
            merged[key] = options[key]

    brightness = _clamp_float(merged.get("brightness"), 0.5, 1.8, 1.0)
    contrast = _clamp_float(merged.get("contrast"), 0.5, 2.0, 1.0)
    sharpness = _clamp_float(merged.get("sharpness"), 0.0, 3.0, 1.0)
    color = _clamp_float(merged.get("color"), 0.0, 2.0, 1.0)
    denoise = int(_clamp_float(merged.get("denoise"), 0.0, 100.0, 0.0))
    auto_contrast = bool(merged.get("autoContrast", False))
    grayscale = bool(merged.get("grayscale", False))
    upscale = 2 if int(_clamp_float(merged.get("upscale"), 1.0, 2.0, 1.0)) == 2 else 1

    with Image.open(file_path) as src:
        orig_w, orig_h = src.size
        im = ImageOps.exif_transpose(src).convert("RGB")

    if denoise > 0:
        try:
            import cv2
            import numpy as np

            arr = np.array(im)
            bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
            strength = max(2.0, round(denoise * 0.12, 2))
            denoised = cv2.fastNlMeansDenoisingColored(bgr, None, strength, strength, 7, 21)
            im = Image.fromarray(cv2.cvtColor(denoised, cv2.COLOR_BGR2RGB))
        except Exception:
            pass

    if auto_contrast:
        try:
            import cv2
            import numpy as np

            arr = np.array(im)
            lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB)
            l_chan, a_chan, b_chan = cv2.split(lab)
            clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
            l_clahe = clahe.apply(l_chan)
            merged_lab = cv2.merge((l_clahe, a_chan, b_chan))
            im = Image.fromarray(cv2.cvtColor(merged_lab, cv2.COLOR_LAB2RGB))
        except Exception:
            im = ImageOps.autocontrast(im, cutoff=1)

    if grayscale:
        im = ImageOps.grayscale(im).convert("RGB")
    elif abs(color - 1.0) > 0.01:
        im = ImageEnhance.Color(im).enhance(color)

    if abs(brightness - 1.0) > 0.01:
        im = ImageEnhance.Brightness(im).enhance(brightness)
    if abs(contrast - 1.0) > 0.01:
        im = ImageEnhance.Contrast(im).enhance(contrast)

    if upscale == 2:
        w, h = im.size
        max_dim = 4096
        scale = min(2.0, max_dim / max(w, h))
        if scale > 1.01:
            im = im.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)

    if abs(sharpness - 1.0) > 0.01:
        im = ImageEnhance.Sharpness(im).enhance(sharpness)

    orig_ext = file_path.suffix.lstrip(".").lower()
    out_ext = "png" if orig_ext == "png" else "jpg"
    buf = io.BytesIO()
    if out_ext == "png":
        im.save(buf, format="PNG", optimize=True)
    else:
        im.save(buf, format="JPEG", quality=92, optimize=True)
    raw_bytes = buf.getvalue()

    return raw_bytes, out_ext, {
        "origWidth": orig_w,
        "origHeight": orig_h,
        "width": im.width,
        "height": im.height,
        "sizeBytes": len(raw_bytes),
        "ext": out_ext,
    }
