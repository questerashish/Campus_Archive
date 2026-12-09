# CampusVault — Offline AI Model Selection, Controls & Workflow

This companion document summarizes the AI Gateway, per-photo facial recognition & tagging, and privacy controls implemented in MCTE Digital Archive (`archive/models.py`, `archive/ai_gateway.py`, `archive/face_recognition.py`, `archive/views.py`).

## Verified Offline Adapters Installed on This Host

| Capability | Active Local Engine / Version | Status | Notes |
|---|---|---|---|
| Document & plaque OCR | `rapidocr-onnxruntime` **1.4.4** (`onnxruntime` **1.24.4**) + Tesseract CLI fallback | **Verified offline** | Tested in `archive/tests.py` on synthetic MCTE plaques |
| Text metadata assistance | Local Ollama daemon (`gemma2:2b` / `qwen2:1.5b`) + deterministic rank-boundary rule parser | **Verified offline** | Tested in `archive/tests.py` |
| Exact duplicate detection | CPU `SHA-256` (`hashlib.sha256`) | **Verified offline** | No ML weights required |
| Near-duplicate detection | CPU 64-bit perceptual difference hash (`dHash` via Pillow) | **Verified offline** | Hamming distance comparison |
| Face detection & recognition | **OpenCV 4.9.0** (`FaceDetectorYN` YuNet `0.22 MB` + `FaceRecognizerSF` SFace `36.90 MB` ONNX) | **Verified offline** | Model weights bundled in `data/models/face/`; zero demographic inference |

### Bundled Face Model Checksums (`data/models/face/`)
- `face_detection_yunet_2023mar.onnx` (`0.22 MB`, sha256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`)
- `face_recognition_sface_2021dec.onnx` (`36.90 MB`, sha256 `0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79`)

## Optional Separate LAN Adapter Candidates (Uninstalled / Standby)

- **Face Grouping Candidates**: InsightFace `buffalo_l` (~326 MB, non-commercial research weights), `antelopev2` (~407 MB), `buffalo_s` (~159 MB).
- **OCR / Caption / Search / Audio / Restoration Candidates**: `PaddleOCR PP-OCRv5`, `Florence-2 base` / `Moondream`, `OpenCLIP ViT-B/32` / `SigLIP`, `Qwen2.5-VL 3B`, `Qwen2.5 3B/7B`, `Whisper small`, `Real-ESRGAN`.

## Facial Recognition & Tagging Workflow, Privacy & Admin Controls

1. **Zero Public Biometric Exposure**: Anonymous welcome/kiosk visitors cannot access `/api/v1/ai/*` (`401 UNAUTHENTICATED`), see no **"Recognize Faces"** buttons or bounding boxes, and `MediaResource` / `/api/v1/bootstrap` never expose embeddings or face boxes publicly.
2. **Admin Governance & Opt-In Turn-On**: Under **AI Gateway, Consent & Review** (`#view-ai`), Admin can toggle `face_grouping` ON/OFF, adjust cosine `similarityThreshold` (default `0.38`), configure collection consents, or click **Purge Face Embeddings**.
3. **Per-Photo On-Demand Recognition (`Recognize Faces`)**: Signed-in Staff/Admin can click **Recognize Faces** on any photo card, carousel, lightbox, or edit modal (`POST /api/v1/ai/photos/<id>/recognize-faces`).
4. **Human Review & Tagging**: Staff see numbered boxes (`1..N`) over the photo alongside quick-pick dropdowns populated from the photo's **Named Roll** plus suggested matches against previously human-confirmed faces. Confirming a face syncs the approved name into searchable `MediaResource.named_roll` while keeping all biometric vectors strictly isolated on the server.
