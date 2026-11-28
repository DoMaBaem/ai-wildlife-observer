from PIL import Image

from .domain import Detection
from .runtime import DemoDevices


class VideoFileDevices(DemoDevices):
    def __init__(self, fixture, video, model):
        super().__init__(fixture)
        import cv2
        from ultralytics import YOLO

        if not video.is_file():
            raise FileNotFoundError(video)
        if not model.is_dir():
            raise FileNotFoundError(model)
        self.cv2 = cv2
        self.model = YOLO(str(model), task="detect")
        self.capture = cv2.VideoCapture(str(video))
        if not self.capture.isOpened():
            self.capture.release()
            raise RuntimeError(f"Could not open {video}")

    def frame(self, state):
        ok, frame = self.capture.read()
        if not ok:
            return None
        result = self.model.track(frame, tracker="bytetrack.yaml", persist=True, device="cpu",
                                  imgsz=640, verbose=False)[0]
        image = Image.fromarray(self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2RGB))
        boxes = result.boxes
        if boxes is None or boxes.id is None:
            return image, []
        detections = [
            Detection(int(track_id), result.names[int(label)], float(score), tuple(box))
            for track_id, label, score, box in zip(boxes.id.tolist(), boxes.cls.tolist(),
                                                   boxes.conf.tolist(), boxes.xyxyn.tolist())
        ]
        return image, detections

    def close(self):
        self.capture.release()
