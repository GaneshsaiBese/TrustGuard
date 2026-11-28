"""CPU-only document, selfie and liveness forensic analysis."""
from __future__ import annotations

import io
import hashlib
import re
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageEnhance
from rapidocr_onnxruntime import RapidOCR
from rapidfuzz import fuzz
from loguru import logger


def compute_final_risk_score(
    id_face_missing: bool,
    video_face_count: int,
    face_similarity: float,
    ocr_mismatch_score: float,
    ela_tampering_score: float,
    deepfake_score: float,
    active_liveness_score: float,
    virtual_cam: bool,
    linked_cluster_score: float,
    no_hr_offer: bool,
    hr_offer_mismatch_score: float,
) -> float:
    """Return the shared non-dilutable weighted max-pooling risk score."""
    r_doc = 1.0 if id_face_missing else max(ela_tampering_score, ocr_mismatch_score)
    r_bio = (
        1.0
        if video_face_count != 1 or face_similarity < 0.58
        else max(0.0, (0.85 - face_similarity) * 1.2)
    )
    r_live = max(
        deepfake_score,
        1.0 - active_liveness_score,
        1.0 if virtual_cam else 0.0,
    )
    r_ctx = max(
        linked_cluster_score,
        0.15 if no_hr_offer else hr_offer_mismatch_score,
    )

    s_base = (0.30 * r_doc) + (0.35 * r_bio) + (0.20 * r_live) + (0.15 * r_ctx)
    s_floor = max(0.90 * r_doc, 0.92 * r_bio, 0.85 * r_live, 0.80 * r_ctx)
    failing_pillars = sum(1 for risk in (r_doc, r_bio, r_live, r_ctx) if risk >= 0.60)
    compound_bonus = 0.08 * max(0, failing_pillars - 1)
    return round(min(1.0, max(s_base, s_floor) + compound_bonus), 4)


def check_image_quality(img: np.ndarray) -> dict[str, Any]:
    """Gate blurry or poorly illuminated captures before fraud scoring."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    variance = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(np.mean(gray))
    glare = float(np.mean(gray >= 250))
    poor_lighting = brightness < 55 or brightness > 205
    blurry = variance < 70
    glare_detected = glare > 0.12
    guidance = []
    if blurry:
        guidance.append("Hold the camera steady and refocus until the ID or face details are sharp.")
    if brightness < 55:
        guidance.append("Move to a brighter, evenly lit location.")
    elif brightness > 205 or glare_detected:
        guidance.append("Reduce backlight or glare and avoid direct reflections on the camera.")
    return {
        "laplacian_variance": round(variance, 2),
        "brightness": round(brightness, 2),
        "glare_ratio": round(glare, 4),
        "glare_detected": glare_detected,
        "blurry": blurry,
        "poor_lighting": poor_lighting,
        "quality_ok": not (blurry or poor_lighting or glare_detected),
        "prompt": "RECAPTURE_QUALITY" if blurry or poor_lighting or glare_detected else None,
        "guidance": " ".join(guidance),
    }


def _sample_video_frames(path: str, count: int = 8) -> list[np.ndarray]:
    """Sample evenly spaced frames from a video without retaining the whole clip."""
    capture = cv2.VideoCapture(path)
    if not capture.isOpened():
        capture.release()
        raise ValueError("Selfie video could not be opened")
    frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    frames: list[np.ndarray] = []
    if frame_count > 0:
        for index in np.linspace(0, max(0, frame_count - 1), min(count, frame_count), dtype=int):
            capture.set(cv2.CAP_PROP_POS_FRAMES, int(index))
            ok, frame = capture.read()
            if ok and frame is not None:
                frames.append(frame)
    else:
        index = 0
        while len(frames) < count:
            ok, frame = capture.read()
            if not ok:
                break
            if index % 3 == 0:
                frames.append(frame)
            index += 1
    capture.release()
    if not frames:
        raise ValueError("Selfie video contains no readable frames")
    return frames


def _frame_moire_score(gray: np.ndarray) -> float:
    """Estimate periodic screen-grid energy in high spatial frequencies."""
    height, width = gray.shape
    window = np.outer(np.hanning(height), np.hanning(width))
    spectrum = np.fft.fftshift(np.abs(np.fft.fft2(gray.astype(np.float32) * window)))
    center_y, center_x = height // 2, width // 2
    y, x = np.ogrid[:height, :width]
    radius = np.sqrt(((y - center_y) / max(1, height)) ** 2 + ((x - center_x) / max(1, width)) ** 2)
    high = spectrum[(radius > 0.18) & (radius < 0.48)]
    if high.size == 0:
        return 0.0
    baseline = float(np.median(high)) + 1e-6
    peak_ratio = float(np.percentile(high, 99.8) / baseline)
    return round(float(np.clip((peak_ratio - 12) / 55, 0, 1)), 4)


def _face_observations(
    frames: list[np.ndarray],
) -> tuple[list[dict[str, float] | None], list[np.ndarray | None], list[int]]:
    """Measure normalized face bounds and challenge features using MediaPipe landmarks."""
    observations: list[dict[str, float] | None] = []
    crops: list[np.ndarray | None] = []
    face_counts: list[int] = []
    try:
        import mediapipe as mp

        with mp.solutions.face_mesh.FaceMesh(
            static_image_mode=True,
            max_num_faces=10,
            refine_landmarks=True,
            min_detection_confidence=0.5,
        ) as mesh:
            for frame in frames:
                height, width = frame.shape[:2]
                result = mesh.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                if not result.multi_face_landmarks:
                    face_counts.append(0)
                    observations.append(None)
                    crops.append(None)
                    continue
                face_counts.append(len(result.multi_face_landmarks))
                points = result.multi_face_landmarks[0].landmark
                xs = np.asarray([point.x for point in points])
                ys = np.asarray([point.y for point in points])
                x1, x2 = int(xs.min() * width), int(xs.max() * width)
                y1, y2 = int(ys.min() * height), int(ys.max() * height)
                left_eye = abs(points[159].y - points[145].y) / max(0.001, abs(points[33].x - points[133].x))
                right_eye = abs(points[386].y - points[374].y) / max(0.001, abs(points[362].x - points[263].x))
                mouth_width = abs(points[61].x - points[291].x)
                mouth_open = abs(points[13].y - points[14].y) / max(0.001, mouth_width)
                eye_mid = (points[33].x + points[263].x) / 2
                nose = points[1].x
                observations.append({
                    "center_x": (x1 + x2) / (2 * width),
                    "center_y": (y1 + y2) / (2 * height),
                    "width": max(0, x2 - x1) / width,
                    "height": max(0, y2 - y1) / height,
                    "yaw": (nose - eye_mid) / max(0.001, abs(points[33].x - points[263].x)),
                    "blink": (left_eye + right_eye) / 2,
                    "smile": mouth_open,
                })
                pad_x, pad_y = int((x2 - x1) * 0.12), int((y2 - y1) * 0.12)
                crops.append(frame[max(0, y1-pad_y):min(height, y2+pad_y), max(0, x1-pad_x):min(width, x2+pad_x)])
    except Exception as exc:
        logger.debug("MediaPipe multi-face analysis unavailable: {}", exc)
        observations.clear()
        crops.clear()
        face_counts.clear()
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        for frame in frames:
            height, width = frame.shape[:2]
            faces = cascade.detectMultiScale(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 1.1, 4)
            face_counts.append(len(faces))
            if not len(faces):
                observations.append(None)
                crops.append(None)
                continue
            x, y, w, h = max(faces, key=lambda rect: rect[2] * rect[3])
            observations.append({
                "center_x": (x + w / 2) / width,
                "center_y": (y + h / 2) / height,
                "width": w / width,
                "height": h / height,
                "yaw": 0.0,
                "blink": 1.0,
                "smile": 0.0,
            })
            crops.append(frame[y:y+h, x:x+w])
    return observations, crops, face_counts


def analyze_selfie_liveness(
    img_path: str,
    challenge_type: str,
    virtual_cam_flag: bool,
    session_dir: str | None = None,
) -> dict[str, Any]:
    """Score still or sampled video media for liveness, replay and synthetic texture signals."""
    is_video = Path(img_path).suffix.lower() in {".mp4", ".webm", ".mov", ".avi"}
    frames = _sample_video_frames(img_path, count=8) if is_video else []
    if not is_video:
        image = cv2.imread(img_path)
        if image is None:
            raise ValueError("Selfie image is missing or unreadable")
        frames = [image]

    observations, face_crops, frame_face_counts = _face_observations(frames)
    face_detected = any(item is not None for item in observations)
    if any(count > 1 for count in frame_face_counts):
        video_face_count = max(frame_face_counts, default=0)
    elif frame_face_counts and all(count == 1 for count in frame_face_counts):
        video_face_count = 1
    else:
        video_face_count = 0
    valid_observations = [item for item in observations if item is not None]
    moire_scores = [_frame_moire_score(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)) for frame in frames]
    moire_score = float(np.mean(moire_scores))
    texture_values = [
        float(np.std(cv2.Laplacian(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.CV_64F)))
        for crop in face_crops if crop is not None and crop.size
    ]
    texture_variance = float(np.mean(texture_values)) if texture_values else 0.0

    boundary_jumps: list[float] = []
    for before, after in zip(observations, observations[1:]):
        if before is None and after is None:
            continue
        if before is None or after is None:
            boundary_jumps.append(0.75)
        else:
            boundary_jumps.append(
                abs(after["center_x"] - before["center_x"])
                + abs(after["center_y"] - before["center_y"])
                + abs(after["width"] - before["width"])
            )
    flicker_score = float(np.clip(np.mean(boundary_jumps) * 4, 0, 1)) if boundary_jumps else 0.0
    challenge = challenge_type.upper()
    challenge_score = 0.0
    if len(valid_observations) >= 3:
        yaw_span = max(item["yaw"] for item in valid_observations) - min(item["yaw"] for item in valid_observations)
        blink_span = max(item["blink"] for item in valid_observations) - min(item["blink"] for item in valid_observations)
        smile_span = max(item["smile"] for item in valid_observations) - min(item["smile"] for item in valid_observations)
        if challenge in {"TURN_LEFT", "TURN_RIGHT"}:
            challenge_score = float(np.clip(yaw_span * 2.5, 0, 1))
        elif challenge == "BLINK":
            challenge_score = float(np.clip(blink_span * 8, 0, 1))
        elif challenge == "SMILE":
            challenge_score = float(np.clip(smile_span * 8, 0, 1))
    flags: list[str] = []
    if moire_score >= 0.18:
        flags.append("High-frequency screen Moiré grid detected")
    if is_video and flicker_score >= 0.18:
        flags.append("Unnatural temporal face-boundary flicker across frames")
    over_smoothing = float(np.clip((22 - texture_variance) / 22, 0, 1)) if texture_values else 0.0
    if face_detected and over_smoothing >= 0.45:
        flags.append("Synthetic skin over-smoothing")
    if not face_detected:
        flags.append("No face detected in selfie media")
    if video_face_count != 1:
        flags.append("CRITICAL: Invalid face count in Video-KYC frame (expected 1 solo applicant)")
    if is_video and challenge_score < 0.15:
        flags.append(f"Active {challenge.replace('_', ' ').lower()} challenge not verified")
    if not is_video:
        flags.append("Temporal liveness unavailable for a still image")

    quality = check_image_quality(frames[len(frames) // 2])
    deepfake_score = float(np.clip(
        0.30 * moire_score
        + 0.20 * flicker_score
        + 0.18 * over_smoothing
        + 0.12 * (1 - challenge_score)
        + 0.05 * float(virtual_cam_flag)
        + 0.15 * float(not face_detected),
        0,
        1,
    ))
    liveness_score = float(np.clip(1 - deepfake_score, 0, 1))
    if not face_detected:
        liveness_score = min(liveness_score, 0.15)
    representative_frame_path = None
    if session_dir:
        output_dir = Path(session_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        representative_frame_path = output_dir / "selfie_frame.png"
        cv2.imwrite(str(representative_frame_path), frames[len(frames) // 2])
        representative_frame_path = str(representative_frame_path)
    return {
        "face_detected": face_detected,
        "video_face_count": video_face_count,
        "face_counts_per_frame": frame_face_counts,
        "frame_count": len(frames),
        "challenge_type": challenge_type,
        "challenge_score": round(challenge_score, 4),
        "moire_score": round(moire_score, 4),
        "texture_variance": round(texture_variance, 4),
        "temporal_flicker_score": round(flicker_score, 4),
        "deepfake_score": round(deepfake_score, 4),
        "liveness_score": round(liveness_score, 4),
        "replay_risk": round(max(deepfake_score, 1 - liveness_score), 4),
        "forensic_flags": flags,
        "virtual_cam": virtual_cam_flag,
        "virtual_camera_detected": virtual_cam_flag,
        "quality": quality,
        "representative_frame_path": representative_frame_path,
    }


def _ocr_text(img_path: str) -> str:
    try:
        engine = RapidOCR()
        result, _elapsed = engine(img_path)
        if not result:
            return ""
        return " ".join(str(item[1]) for item in result)
    except Exception as exc:
        logger.warning("OCR extraction failed for {}: {}", Path(img_path).name, exc)
        return ""


def _normalize_date(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if len(digits) != 8:
        return digits
    for pattern in ("%Y%m%d", "%d%m%Y", "%m%d%Y"):
        try:
            return __import__("datetime").datetime.strptime(digits, pattern).strftime("%Y%m%d")
        except ValueError:
            continue
    return digits


def _best_corpus_match(expected: str, corpus: str) -> tuple[str, int]:
    """Find the best OCR token window for an unlabeled ID field."""
    tokens = re.findall(r"[A-Za-z0-9./-]+", corpus)
    if not tokens:
        return "", 0
    target_length = max(1, len(expected.split()))
    candidates = []
    for start in range(len(tokens)):
        for width in range(max(1, target_length - 1), target_length + 3):
            candidate = " ".join(tokens[start:start + width])
            if candidate:
                candidates.append(candidate)
    if not candidates:
        return "", 0
    best = max(candidates, key=lambda item: fuzz.partial_ratio(expected.lower(), item.lower()))
    return best, int(fuzz.partial_ratio(expected.lower(), best.lower()))


def derive_face_hash(img_path: str) -> str:
    """Create a compact perceptual hash of the detected face for graph matching."""
    image = cv2.imread(img_path)
    if image is None:
        return ""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    faces = cascade.detectMultiScale(gray, 1.1, 4)
    if len(faces):
        x, y, width, height = max(faces, key=lambda rect: rect[2] * rect[3])
        gray = gray[y:y + height, x:x + width]
    normalized = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    dct = cv2.dct(normalized)
    low = dct[:8, :8]
    median = float(np.median(low[1:, 1:]))
    bits = (low > median).astype(np.uint8).tobytes()
    return hashlib.sha256(bits).hexdigest()[:32]


def _ela(path: str, output_path: Path) -> float:
    """Save a JPEG recompression error heatmap and return normalized severity."""
    original = Image.open(path).convert("RGB")
    buffer = io.BytesIO()
    original.save(buffer, "JPEG", quality=90)
    buffer.seek(0)
    recompressed = Image.open(buffer)
    diff = ImageChops.difference(original, recompressed)
    diff = ImageEnhance.Brightness(diff).enhance(8)
    diff.save(output_path)
    arr = np.asarray(diff).astype(np.float32)
    severity = float(np.mean(arr) / 255)
    return round(min(1.0, severity * 3.0), 4)


def _mediapipe_landmarks(image: np.ndarray) -> Any | None:
    """Return one detected face's landmarks when MediaPipe is available."""
    try:
        import mediapipe as mp

        with mp.solutions.face_mesh.FaceMesh(
            static_image_mode=True,
            max_num_faces=1,
            refine_landmarks=True,
            min_detection_confidence=0.5,
        ) as mesh:
            result = mesh.process(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        return result.multi_face_landmarks[0].landmark if result.multi_face_landmarks else None
    except Exception as exc:
        logger.debug("MediaPipe face geometry unavailable: {}", exc)
        return None


def _normalized_landmark_geometry(points: Any, width: int, height: int) -> dict[str, float] | None:
    """Anchor landmarks at the nose, align the eye line, and normalize by eye distance."""
    coordinates = np.asarray(
        [(point.x * width, point.y * height) for point in points],
        dtype=np.float32,
    )
    nose = coordinates[1]
    eye_axis = coordinates[263] - coordinates[33]
    eye_distance = float(np.linalg.norm(eye_axis))
    if eye_distance <= 1e-6:
        return None

    angle = float(np.arctan2(eye_axis[1], eye_axis[0]))
    cosine, sine = float(np.cos(angle)), float(np.sin(angle))
    rotation = np.asarray([[cosine, sine], [-sine, cosine]], dtype=np.float32)
    normalized = ((coordinates - nose) @ rotation.T) / eye_distance
    face_width = float(np.ptp(normalized[:, 0]))
    face_height = float(np.ptp(normalized[:, 1]))
    brow_y = (normalized[105, 1] + normalized[334, 1]) / 2
    return {
        "eye_spacing": float(np.linalg.norm(normalized[263] - normalized[33])),
        "nose_chin": abs(float(normalized[152, 1])),
        "jaw_width": abs(float(normalized[234, 0] - normalized[454, 0])),
        "brow_mouth": abs(float(normalized[13, 1] - brow_y)),
        "face_aspect": face_width / max(1e-6, face_height),
    }


def _upscale_sharpen_face(crop: np.ndarray) -> np.ndarray:
    """Enlarge small face crops and apply an unsharp mask before comparison."""
    height, width = crop.shape[:2]
    if height == 0 or width == 0:
        return crop
    scale = max(1.0, min(6.0, 256.0 / min(height, width)))
    if scale > 1:
        crop = cv2.resize(
            crop,
            (int(width * scale), int(height * scale)),
            interpolation=cv2.INTER_CUBIC,
        )
    blurred = cv2.GaussianBlur(crop, (0, 0), sigmaX=1.0)
    return cv2.addWeighted(crop, 1.5, blurred, -0.5, 0)


def _face_crop(image: np.ndarray, points: Any) -> np.ndarray | None:
    """Crop a padded face region from MediaPipe landmarks."""
    height, width = image.shape[:2]
    xs = np.asarray([point.x for point in points], dtype=np.float32)
    ys = np.asarray([point.y for point in points], dtype=np.float32)
    x1, x2 = max(0, int(xs.min() * width)), min(width, int(xs.max() * width))
    y1, y2 = max(0, int(ys.min() * height)), min(height, int(ys.max() * height))
    if x2 <= x1 or y2 <= y1:
        return None
    pad_x, pad_y = int((x2 - x1) * 0.12), int((y2 - y1) * 0.12)
    return image[
        max(0, y1 - pad_y):min(height, y2 + pad_y),
        max(0, x1 - pad_x):min(width, x2 + pad_x),
    ]


def _face_profile(image: np.ndarray) -> dict[str, Any] | None:
    """Extract a sharpened face crop and scale/translation/tilt-normalized landmarks."""
    height, width = image.shape[:2]
    points = _mediapipe_landmarks(image)
    crop = _face_crop(image, points) if points else None

    if crop is None:
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(gray, 1.1, 4)
        if not len(faces):
            return None
        x, y, face_width, face_height = max(faces, key=lambda rect: rect[2] * rect[3])
        crop = image[y:y + face_height, x:x + face_width]

    enhanced_crop = _upscale_sharpen_face(crop)
    enhanced_points = _mediapipe_landmarks(enhanced_crop)
    if enhanced_points:
        geometry = _normalized_landmark_geometry(
            enhanced_points,
            enhanced_crop.shape[1],
            enhanced_crop.shape[0],
        )
    elif points:
        geometry = _normalized_landmark_geometry(points, width, height)
    else:
        geometry = None

    if geometry is not None:
        return {"crop": enhanced_crop, "geometry": geometry, "landmarks_detected": True}
    return {
        "crop": enhanced_crop,
        "geometry": {"face_aspect": enhanced_crop.shape[1] / max(1, enhanced_crop.shape[0])},
        "landmarks_detected": False,
    }


def _structural_similarity(first: np.ndarray, second: np.ndarray) -> float:
    """Compute an SSIM-style similarity score without an optional imaging dependency."""
    a = cv2.resize(cv2.cvtColor(first, cv2.COLOR_BGR2GRAY), (128, 128)).astype(np.float64)
    b = cv2.resize(cv2.cvtColor(second, cv2.COLOR_BGR2GRAY), (128, 128)).astype(np.float64)
    a = cv2.equalizeHist(a.astype(np.uint8)).astype(np.float64)
    b = cv2.equalizeHist(b.astype(np.uint8)).astype(np.float64)
    mean_a, mean_b = float(a.mean()), float(b.mean())
    variance_a, variance_b = float(a.var()), float(b.var())
    covariance = float(np.mean((a - mean_a) * (b - mean_b)))
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    score = ((2 * mean_a * mean_b + c1) * (2 * covariance + c2)) / (
        (mean_a**2 + mean_b**2 + c1) * (variance_a + variance_b + c2)
    )
    return float(np.clip(score, 0, 1))


def _face_match(
    id_path: str,
    selfie_path: str,
    applicant_photo_path: str | None = None,
) -> dict[str, Any]:
    id_image = cv2.imread(id_path)
    if id_image is None:
        return {
            "face_similarity": 0.0,
            "geometric_similarity": 0.0,
            "structural_similarity": 0.0,
            "face_detected_id": False,
            "face_detected_selfie": False,
            "face_detected_applicant_photo": False,
            "id_face_missing": True,
            "face_mismatch": True,
            "face_mismatch_risk": 0.88,
            "source_face_matches": {},
        }
    id_face = _face_profile(id_image)
    sources = {"video_kyc": selfie_path}
    if applicant_photo_path:
        sources["applicant_photo"] = applicant_photo_path

    source_matches: dict[str, dict[str, Any]] = {}
    for source_name, source_path in sources.items():
        if source_name == "video_kyc":
            try:
                source_images = _sample_video_frames(source_path, count=4)
            except ValueError as exc:
                logger.debug("Unable to sample video for face matching: {}", exc)
                source_images = []
        else:
            source_image = cv2.imread(source_path)
            source_images = [source_image] if source_image is not None else []
        source_faces = [
            profile
            for image in source_images
            if (profile := _face_profile(image)) is not None
        ]
        if id_face is None or not source_faces:
            source_matches[source_name] = {
                "face_similarity": 0.0,
                "geometric_similarity": 0.0,
                "structural_similarity": 0.0,
                "face_detected": False,
                "face_mismatch": True,
                "sampled_frame_count": len(source_images),
                "face_frames_detected": len(source_faces),
            }
            continue

        frame_matches = []
        for source_face in source_faces:
            first_geometry = id_face["geometry"]
            second_geometry = source_face["geometry"]
            shared = set(first_geometry).intersection(second_geometry)
            relative_differences = [
                abs(float(first_geometry[key]) - float(second_geometry[key]))
                / max(abs(float(first_geometry[key])), abs(float(second_geometry[key])), 0.05)
                for key in shared
            ]
            geometry_score = (
                float(1 / (1 + 2 * np.mean(relative_differences)))
                if relative_differences
                else 0.0
            )
            structural_score = _structural_similarity(id_face["crop"], source_face["crop"])
            combined_score = float(np.clip(0.7 * geometry_score + 0.3 * structural_score, 0, 1))
            frame_matches.append({
                "face_similarity": round(combined_score, 4),
                "geometric_similarity": round(geometry_score, 4),
                "structural_similarity": round(structural_score, 4),
            })
        best_match = max(frame_matches, key=lambda match: match["face_similarity"])
        source_matches[source_name] = {
            **best_match,
            "face_detected": True,
            "face_mismatch": best_match["face_similarity"] < 0.58,
            "sampled_frame_count": len(source_images),
            "face_frames_detected": len(source_faces),
        }

    similarities = [item["face_similarity"] for item in source_matches.values()]
    geometry_scores = [item["geometric_similarity"] for item in source_matches.values()]
    structural_scores = [item["structural_similarity"] for item in source_matches.values()]
    combined_score = min(similarities, default=0.0)
    mismatch = id_face is None or any(
        item["face_mismatch"] for item in source_matches.values()
    )
    video_match = source_matches["video_kyc"]
    photo_match = source_matches.get("applicant_photo")
    face_mismatch_risk = max(0.88, 1 - combined_score) if mismatch else 1 - combined_score
    return {
        "face_similarity": round(combined_score, 4),
        "geometric_similarity": round(min(geometry_scores, default=0.0), 4),
        "structural_similarity": round(min(structural_scores, default=0.0), 4),
        "face_detected_id": id_face is not None,
        "face_detected_selfie": bool(video_match["face_detected"]),
        "face_detected_applicant_photo": bool(photo_match and photo_match["face_detected"]),
        "id_face_missing": id_face is None,
        "face_mismatch": mismatch,
        "face_mismatch_risk": round(face_mismatch_risk, 4),
        "source_face_matches": source_matches,
    }


def analyze_document(
    id_img_path: str,
    selfie_img_path: str,
    form_data: dict,
    session_dir: str,
    applicant_photo_path: str | None = None,
) -> dict[str, Any]:
    """Perform OCR, fuzzy form matching, tamper analysis and face comparison."""
    session_path = Path(session_dir)
    session_path.mkdir(parents=True, exist_ok=True)
    heatmap_path = session_path / "ela_heatmap.png"
    ela_severity = _ela(id_img_path, heatmap_path)
    ocr_text = _ocr_text(id_img_path)
    safe_text = re.sub(r"[^\x20-\x7E\n]", " ", ocr_text)
    ocr_fields: dict[str, str] = {}
    patterns = {
        "full_name": r"\bname\s*[:\-]?\s*(.+?)(?=\s+\bDOB\b|\s+\bID\b|$)",
        "dob": r"\bDOB\s*[:\-]?\s*([0-9][0-9./-]{5,})",
        "employee_id": r"\b(?:employee\s+)?ID\s*[:#\-]?\s*([A-Z0-9-]{4,})",
        "nationality": r"\bnationality\s*[:\-]?\s*([A-Za-z ]{2,30})",
    }
    for field, pattern in patterns.items():
        match = re.search(pattern, safe_text, re.IGNORECASE)
        if match:
            ocr_fields[field] = match.group(1).strip(" .:-")
    for field in ("full_name", "employee_id", "nationality"):
        expected = str(form_data.get(field, "")).strip()
        if expected and not ocr_fields.get(field):
            candidate, confidence = _best_corpus_match(expected, safe_text)
            if confidence >= 65:
                ocr_fields[field] = candidate
    expected_dob = str(form_data.get("dob", "")).strip()
    if expected_dob and not ocr_fields.get("dob"):
        dates = re.findall(r"\b\d{1,4}[./-]\d{1,2}[./-]\d{2,4}\b", safe_text)
        if dates:
            ocr_fields["dob"] = max(
                dates,
                key=lambda value: fuzz.ratio(_normalize_date(expected_dob), _normalize_date(value)),
            )
    diffs: dict[str, dict[str, Any]] = {}
    mismatch_count = 0
    for field in ("full_name", "dob", "employee_id", "nationality"):
        expected = str(form_data.get(field, "")).strip()
        ocr_value = ocr_fields.get(field, "")
        if not expected:
            score = 100
        elif field == "dob" and ocr_value:
            score = 100 if _normalize_date(expected) == _normalize_date(ocr_value) else 0
        elif field == "employee_id" and ocr_value:
            score = 100 if re.sub(r"[^A-Z0-9]", "", expected.upper()) == re.sub(r"[^A-Z0-9]", "", ocr_value.upper()) else 0
        elif ocr_value:
            score = (
                fuzz.partial_ratio(expected.lower(), ocr_value.lower())
                if field == "full_name"
                else fuzz.ratio(expected.lower(), ocr_value.lower())
            )
        else:
            score = 0
        diffs[field] = {
            "form": expected,
            "ocr_value": ocr_value,
            "ocr_match_score": round(score / 100, 4),
            "matched": score >= 75,
        }
        if expected and score < 75:
            mismatch_count += 1
    face_match = _face_match(id_img_path, selfie_img_path, applicant_photo_path)
    flags = []
    if face_match["id_face_missing"]:
        flags.append("CRITICAL: No portrait face detected on ID document (invalid ID)")
    if face_match["face_mismatch"]:
        flags.append("CRITICAL: Selfie/Video face does not match Government ID portrait")
    return {
        "ocr_text": safe_text,
        "ocr_fields": ocr_fields,
        "ocr_diff": diffs,
        "mismatch_count": mismatch_count,
        "ela_severity": ela_severity,
        "ela_heatmap_path": str(heatmap_path),
        **face_match,
        "forensic_flags": flags,
    }
