from pathlib import Path

from PIL import Image

from .domain import Detection, SPECIES


DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[1] / "model_development" / "models" / "best_ncnn_model"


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


class WildlifeDetector:
    """Run the same NCNN model and persistent ByteTrack instance for one video stream."""

    def __init__(self, model_dir: Path):
        from ultralytics import YOLO

        for name in ("model.ncnn.bin", "model.ncnn.param", "metadata.yaml"):
            if not (model_dir / name).is_file():
                raise FileNotFoundError(model_dir / name)
        self.model = YOLO(str(model_dir), task="detect")

    def detect(self, bgr):
        result = self.model.track(bgr, tracker="bytetrack.yaml", persist=True,
                                  device="cpu", imgsz=640, verbose=False)[0]
        image = Image.fromarray(bgr[:, :, ::-1].copy())
        boxes = result.boxes
        if boxes is None or boxes.id is None:
            return image, []
        detections = []
        for track_id, label, score, box in zip(boxes.id.tolist(), boxes.cls.tolist(),
                                               boxes.conf.tolist(), boxes.xyxyn.tolist()):
            species = result.names[int(label)]
            if species not in SPECIES:
                raise ValueError(f"Unexpected model class: {species}")
            if is_obscured_detection(bgr, box):
                continue
            detections.append(Detection(int(track_id), species, float(score), tuple(box)))
        return image, detections
