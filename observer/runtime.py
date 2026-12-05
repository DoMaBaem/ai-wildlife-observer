from collections import OrderedDict, deque
from io import BytesIO
import logging
from math import sin
from pathlib import Path
from threading import Condition, Event, RLock, Thread
from time import monotonic
from uuid import uuid4

from PIL import Image, ImageDraw

from .control import TrackingConfig, TrackingControl
from .domain import Detection, utc_now
from .store import Store
from .vision import rgb_image


LOG = logging.getLogger(__name__)
OVERLAY_MAX_AGE_SECONDS = 1.8


class LatestFrame:
    def __init__(self):
        self.ready = Condition()
        self.version = 0
        self.jpeg = None
        self.captured_at = None
        self.viewers = 0
        self.closed = False

    def publish(self, jpeg, captured_at):
        with self.ready:
            self.version += 1
            self.jpeg = jpeg
            self.captured_at = captured_at
            self.ready.notify_all()

    def close(self):
        with self.ready:
            self.closed = True
            self.ready.notify_all()

    def stream(self):
        with self.ready:
            self.viewers += 1
            previous = self.version
        try:
            while True:
                with self.ready:
                    self.ready.wait_for(lambda: self.closed or previous != self.version)
                    if self.closed:
                        return
                    previous, jpeg, captured_at = self.version, self.jpeg, self.captured_at
                header = (f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}\r\n"
                          f"X-Capture-Monotonic: {captured_at:.6f}\r\n\r\n").encode("ascii")
                yield header + jpeg + b"\r\n"
        finally:
            with self.ready:
                self.viewers -= 1


def jpeg_bytes(image):
    with BytesIO() as output:
        image.save(output, format="JPEG", quality=83)
        return output.getvalue()


class DemoDevices:
    def __init__(self, fixture: Path):
        with Image.open(fixture) as source:
            self.scene = source.convert("RGB")
        self.started = monotonic()
        self.led = True

    def move(self, pan_deg, tilt_deg):
        pass

    def set_led(self, on):
        self.led = on

    def sample(self):
        t = monotonic() - self.started
        return round(20.8 + 2 * sin(t / 19), 1), round(61 + 9 * sin(t / 27), 1), int(1900 + 620 * sin(t / 47))

    def frame(self, state):
        elapsed = monotonic() - self.started
        cycle, phase = divmod(elapsed, 24)
        image = self.scene.copy()
        if 9 <= phase < 11 or phase >= 18:
            area = (200, 135, 505, 325)
            background = self.scene.crop((0, 35, 305, 225))
            image.paste(background, area)
            return image, []
        shift = round(68 * sin(phase / 2.8) - (state["pan_deg"] - 90) * 4)
        shift = max(-90, min(90, shift))
        background = image.copy()
        image.paste(background, (shift, 0))
        width, height = image.size
        box = ((228 + shift) / width, 170 / height, (476 + shift) / width, 283 / height)
        return image, [Detection(int(cycle) + 1, "Domestic Cat", 0.94, box)]


class Observer:
    def __init__(self, store: Store, devices, config=None, frame_period=0.15, sample_period=2.0):
        self.store = store
        self.devices = devices
        self.control = TrackingControl(devices, config or TrackingConfig(), interest_species=store.interest_species(),
                                       save_interest_species=store.save_interest_species)
        self.frame_period, self.sample_period = frame_period, sample_period
        self.frames = LatestFrame()
        self.capture_bgr = getattr(devices, "capture_bgr", None)
        self.detection_frames = LatestFrame() if self.capture_bgr else self.frames
        self.capture_ready = Condition()
        self.latest_capture = None
        self.overlay = None
        self.run_id = uuid4().hex
        self.stopping = Event()
        self.threads = []
        self.commands = OrderedDict()
        self.appearances = deque(maxlen=100)
        self.frame_times = deque(maxlen=30)
        self.command_latencies = deque(maxlen=30)
        self.publish = lambda topic, payload: None
        self.lock = RLock()

    def snapshot(self):
        with self.lock:
            return {"state": self.control.state(), "appearances": list(self.appearances)}

    def command(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("명령은 JSON 객체여야 해요.")
        key, action = payload.get("request_id"), payload.get("action")
        if not isinstance(key, str) or not 1 <= len(key) <= 100:
            raise ValueError("request_id를 확인해 주세요.")
        if not isinstance(action, str) or action not in {"set_auto", "set_target", "move_camera"}:
            raise ValueError("지원하지 않는 제어 명령이에요.")
        with self.lock:
            previous = self.commands.get(key)
            if previous is not None and previous != payload:
                raise ValueError("이미 사용한 request_id예요.")
            if previous is None:
                self.control.command(action, payload)
                self.commands[key] = payload.copy()
                if len(self.commands) > 4096:
                    self.commands.popitem(last=False)
            result = self.control.state(key)
            self.publish("state", result)
            return result

    def agent_tracking(self, species, enabled):
        with self.lock:
            self.control.set_tracking(species, enabled)
            self.publish("state", self.control.state())

    def agent_set_target(self, species):
        names = (species,) if isinstance(species, str) else species
        with self.lock:
            self.control.add_interest_species(names)
            self.publish("state", self.control.state())

    def agent_remove_interest_species(self, species, *, stop_tracking=False):
        with self.lock:
            removed = self.control.remove_interest_species(species, stop_tracking=stop_tracking)
            self.publish("state", self.control.state())
            return removed

    def agent_update_interest_species(self, add, remove):
        with self.lock:
            changed = self.control.update_interest_species(add, remove)
            self.publish("state", self.control.state())
            return changed

    def button_pressed(self):
        with self.lock:
            if self.stopping.is_set():
                return
            try:
                self.control.command("toggle_auto", {})
            except ValueError as error:
                LOG.info("Button: %s", error)
            self.publish("state", self.control.state())

    def performance(self):
        with self.lock:
            times = list(self.frame_times)
            latencies = list(self.command_latencies)
        fps = None
        if len(times) >= 2 and times[-1] > times[0] and monotonic() - times[-1] < 5:
            fps = round((len(times) - 1) / (times[-1] - times[0]), 2)
        memory = {}
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            for line in meminfo.read_text().splitlines():
                key, value = line.split(":", 1)
                if key in {"MemAvailable", "SwapTotal", "SwapFree"}:
                    memory[key] = int(value.split()[0])
        return {
            "tracking_fps": fps,
            "capture_to_servo_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
            "servo_command_samples": len(latencies),
            "available_ram_kib": memory.get("MemAvailable"),
            "swap_used_kib": memory["SwapTotal"] - memory["SwapFree"] if "SwapFree" in memory else None,
        }

    def start(self):
        workers = [("camera", self._camera_loop), ("sensors", self._sensor_loop)]
        if self.capture_bgr:
            workers.insert(0, ("capture", self._capture_loop))
        for name, fn in workers:
            worker = Thread(target=fn, name=name, daemon=True)
            worker.start()
            self.threads.append(worker)

    def stop(self):
        self.stopping.set()
        self.frames.close()
        self.detection_frames.close()
        with self.capture_ready:
            self.capture_ready.notify_all()
        for thread in self.threads:
            thread.join()

    def _capture_loop(self):
        while not self.stopping.is_set():
            try:
                bgr = self.capture_bgr()
            except Exception:
                LOG.exception("Camera capture failed")
                bgr = None
            captured_at = monotonic()
            with self.capture_ready:
                # The detector takes whichever capture is newest when it becomes free.
                self.latest_capture = captured_at, bgr
                if bgr is None:
                    self.overlay = None
                overlay = self.overlay
                self.capture_ready.notify()
            if bgr is None:
                self.stopping.wait(0.25)
                continue
            if self.frames.viewers:
                try:
                    image = rgb_image(bgr)
                    if overlay and captured_at - overlay[0] <= OVERLAY_MAX_AGE_SECONDS:
                        self._draw_detections(image, overlay[1], overlay[2])
                    self.frames.publish(jpeg_bytes(image), captured_at)
                except Exception:
                    LOG.exception("Live preview failed")

    def _camera_loop(self):
        use_pulses = self.control.config.pulse_directions is not None
        pan_key, tilt_key = ("pan_us", "tilt_us") if use_pulses else ("pan_deg", "tilt_deg")
        captured_at = None
        while not self.stopping.is_set():
            try:
                if self.capture_bgr:
                    with self.capture_ready:
                        self.capture_ready.wait_for(lambda: self.stopping.is_set() or (
                            self.latest_capture is not None and self.latest_capture[0] != captured_at))
                        if self.stopping.is_set():
                            return
                        captured_at, bgr = self.latest_capture
                    captured = self.devices.detector.detect(bgr) if bgr is not None else None
                else:
                    captured = self.devices.frame(self.control.state())
                    captured_at = getattr(self.devices, "captured_at", None)
                if captured is None:
                    raise RuntimeError("No camera frame")
                image, detections = captured
                at = utc_now()
                with self.lock:
                    previous = self.control.state()
                    tracked = self.control.frame(monotonic(), detections)
                    state = self.control.state()
                    now = monotonic()
                    self.frame_times.append(now)
                    if captured_at is not None and (previous[pan_key], previous[tilt_key]) != (
                        state[pan_key], state[tilt_key]
                    ):
                        self.command_latencies.append((now - captured_at) * 1000)
                    if state != previous:
                        self.publish("state", state)
                if self.capture_bgr:
                    with self.capture_ready:
                        self.overlay = (captured_at, detections, state["track_id"]) if detections else None
                show_exact = self.detection_frames.viewers > 0
                raw = jpeg_bytes(image) if detections or show_exact else None
                if show_exact:
                    if detections:
                        self._draw_detections(image, detections, state["track_id"])
                    self.detection_frames.publish(jpeg_bytes(image) if detections else raw, captured_at or now)
                if use_pulses and tracked is not None:
                    tracked = tracked[0], state[pan_key], state[tilt_key]
                events = self.store.record_frame(self.run_id, at, detections, raw, tracked, use_pulses=use_pulses)
                with self.lock:
                    for event in events:
                        species = event["species"]
                        if not (state["auto_enabled"] and species in state["interest_species"]
                                and self.control.enabled and species in self.control.targets):
                            continue
                        self.appearances.append(event)
                        self.publish("appearance", event)
            except Exception:
                with self.capture_ready:
                    self.overlay = None
                with self.lock:
                    if self.control.state()["mode"] != "camera_error":
                        self.frame_times.clear()
                        self.command_latencies.clear()
                        LOG.exception("Camera loop failed")
                        self.control.frame(monotonic(), None)
                        self.publish("state", self.control.state())
            self.stopping.wait(self.frame_period)

    @staticmethod
    def _draw_detections(image, detections, active_id):
        draw = ImageDraw.Draw(image)
        for detection in detections:
            left, top, right, bottom = (
                round(value * size) for value, size in zip(detection.box, image.size * 2)
            )
            color = "#ff9f59" if detection.track_id == active_id else "#e9dbcd"
            label = f"{detection.species} | ID {detection.track_id} | {detection.confidence:.0%}"
            draw.rectangle((left, top, right, bottom), outline=color, width=3)
            label_width = draw.textlength(label) + 10
            draw.rectangle((left, max(0, top - 20), left + label_width, max(18, top)), fill="#33251c")
            draw.text((left + 5, max(0, top - 19)), label, fill=color)

    def _sensor_loop(self):
        while not self.stopping.is_set():
            at = utc_now()
            try:
                temperature, humidity, light = self.devices.sample()
            except Exception:
                LOG.exception("Sensor read failed")
                temperature = humidity = light = None
            try:
                self.store.add_sample(at, temperature, humidity, light)
                self.publish("telemetry", self.store.latest_samples(1)[0])
            except Exception:
                LOG.exception("Sensor sample could not be stored or published")
            self.stopping.wait(self.sample_period)
