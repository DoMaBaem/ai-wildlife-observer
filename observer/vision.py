from dataclasses import dataclass, replace
from pathlib import Path
from time import monotonic

from PIL import Image

from .domain import Detection, SPECIES


DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[1] / "model_development" / "models" / "best_ncnn_model"
RELINK_SECONDS = 4.0


def rgb_image(bgr):
    height, width = bgr.shape[:2]
    if not bgr.flags.c_contiguous:
        bgr = bgr.copy()
    return Image.frombytes("RGB", (width, height), bgr, "raw", "BGR")


def is_obscured_detection(image, bounds):
    left, top, right, bottom = bounds
    if (right - left) * (bottom - top) < 0.75:
        return False

    # A hand close to the lens can fill almost the whole detection with a smooth patch.
    # Ignore the outer edges of the box so the visible background does not mask that.
    import cv2
    from numpy import count_nonzero

    height, width = image.shape[:2]
    x1, x2 = round(left * width), round(right * width)
    y1, y2 = round(top * height), round(bottom * height)
    x_pad, y_pad = (x2 - x1) // 8, (y2 - y1) // 8
    core = image[y1 + y_pad:y2 - y_pad, x1 + x_pad:x2 - x_pad]
    intensity = cv2.cvtColor(core, cv2.COLOR_BGR2GRAY)
    # Suppress sensor noise before measuring the texture of an out-of-focus subject.
    smoothed = cv2.GaussianBlur(intensity, (3, 3), 0)
    edges = cv2.Laplacian(smoothed, cv2.CV_32F)
    return count_nonzero(abs(edges) >= 8) / edges.size < 0.03


def appearance_hash(image, box):
    width, height = image.size
    left, top, right, bottom = box
    x1, y1, x2, y2 = round(left * width), round(top * height), round(right * width), round(bottom * height)
    if x2 - x1 < 9 or y2 - y1 < 8:
        return None
    sample = image.crop((x1, y1, x2, y2)).convert("L").resize((9, 8), Image.Resampling.BILINEAR)
    low, high = sample.getextrema()
    if high - low < 22:
        return None
    pixels = sample.tobytes()
    signature = sum(1 << (y * 8 + x) for y in range(8) for x in range(8)
                    if pixels[y * 9 + x] > pixels[y * 9 + x + 1])
    return signature if 8 <= signature.bit_count() <= 56 else None


@dataclass(frozen=True)
class RecentTrack:
    detection: Detection
    seen_at: float
    signature: int | None

    def matches(self, detection, signature):
        if (self.detection.species != detection.species or self.signature is None or signature is None
                or (self.signature ^ signature).bit_count() > 9):
            return False
        previous_x, previous_y = self.detection.center
        x, y = detection.center
        if (previous_x - x) ** 2 + (previous_y - y) ** 2 > 0.12 ** 2:
            return False
        left, top, right, bottom = self.detection.box
        x1, y1, x2, y2 = detection.box
        return (0 < (right - left) / 2 <= x2 - x1 <= (right - left) * 2
                and 0 < (bottom - top) / 2 <= y2 - y1 <= (bottom - top) * 2)


class TrackContinuity:
    """Keep an observation ID through a short, unambiguous ByteTrack interruption."""

    def __init__(self):
        self.raw_to_id = {}
        self.recent = {}
        self.next_id = 1

    def resolve(self, detections, image, now):
        self.recent = {key: track for key, track in self.recent.items() if now - track.seen_at <= RELINK_SECONDS}
        signatures = {d.track_id: appearance_hash(image, d.box) for d in detections}
        resolved = {}
        claimed = set()
        for detection in detections:
            raw = detection.track_id
            identity = self.raw_to_id.get(raw)
            if identity is not None and identity not in claimed:
                resolved[raw] = identity
                claimed.add(identity)

        candidates = {}
        candidate_counts = {}
        for detection in detections:
            raw = detection.track_id
            if raw in resolved:
                continue
            matches = [key for key, track in self.recent.items()
                       if key not in claimed and track.matches(detection, signatures[raw])]
            candidates[raw] = matches
            for match in matches:
                candidate_counts[match] = candidate_counts.get(match, 0) + 1

        result = []
        for detection in detections:
            raw = detection.track_id
            identity = resolved.get(raw)
            if identity is None:
                matches = candidates[raw]
                if len(matches) == 1 and candidate_counts[matches[0]] == 1:
                    identity = matches[0]
                else:
                    identity = self.next_id
                    self.next_id += 1
                self.raw_to_id[raw] = identity
            self.recent[identity] = RecentTrack(detection, now, signatures[raw])
            result.append(replace(detection, track_id=identity))
        return result


class WildlifeDetector:
    """Run the same NCNN model and persistent ByteTrack instance for one video stream."""

    def __init__(self, model_dir: Path):
        from ultralytics import YOLO

        for name in ("model.ncnn.bin", "model.ncnn.param", "metadata.yaml"):
            if not (model_dir / name).is_file():
                raise FileNotFoundError(model_dir / name)
        self.model = YOLO(str(model_dir), task="detect")
        self.continuity = TrackContinuity()

    def detect(self, bgr):
        result = self.model.track(bgr, tracker="bytetrack.yaml", persist=True,
                                  device="cpu", imgsz=640, verbose=False)[0]
        image = rgb_image(bgr)
        boxes = result.boxes
        if boxes is None or boxes.id is None:
            return image, self.continuity.resolve([], image, monotonic())
        detections = []
        for track_id, label, score, box in zip(boxes.id.tolist(), boxes.cls.tolist(),
                                               boxes.conf.tolist(), boxes.xyxyn.tolist()):
            species = result.names[int(label)]
            if species not in SPECIES:
                raise ValueError(f"Unexpected model class: {species}")
            if is_obscured_detection(bgr, box):
                continue
            detections.append(Detection(int(track_id), species, float(score), tuple(box)))
        return image, self.continuity.resolve(detections, image, monotonic())
