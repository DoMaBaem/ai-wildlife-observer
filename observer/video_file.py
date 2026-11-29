from .runtime import DemoDevices
from .vision import WildlifeDetector


class VideoFileDevices(DemoDevices):
    def __init__(self, fixture, video, model):
        super().__init__(fixture)
        import cv2

        if not video.is_file():
            raise FileNotFoundError(video)
        self.detector = WildlifeDetector(model)
        self.capture = cv2.VideoCapture(str(video))
        if not self.capture.isOpened():
            self.capture.release()
            raise RuntimeError(f"Could not open {video}")

    def frame(self, state):
        ok, frame = self.capture.read()
        if not ok:
            return None
        return self.detector.detect(frame)

    def close(self):
        self.capture.release()
