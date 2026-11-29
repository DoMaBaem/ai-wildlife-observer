from pathlib import Path

from PIL import Image

from .domain import Detection, SPECIES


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
            detections.append(Detection(int(track_id), species, float(score), tuple(box)))
        return image, detections
