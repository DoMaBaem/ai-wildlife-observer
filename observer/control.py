from dataclasses import dataclass
from threading import RLock

from .domain import Detection, MotionOutput, SPECIES


@dataclass(frozen=True)
class TrackingConfig:
    dead_zone: float = 0.06
    gain: float = 12.0
    max_step: float = 4.0
    manual_step: float = 6.0
    lost_seconds: float = 1.2
    search_seconds: float = 2.0
    pan_center: float = 90.0
    tilt_center: float = 90.0
    pan_bounds: tuple[float, float] = (45.0, 135.0)
    tilt_bounds: tuple[float, float] = (55.0, 125.0)


def _clamp(value, limits):
    return max(limits[0], min(value, limits[1]))


class TrackingControl:
    def __init__(self, output: MotionOutput, config: TrackingConfig):
        self.output = output
        self.config = config
        self.lock = RLock()
        self.target = None
        self.enabled = False
        self.mode = "off"
        self.pan = config.pan_center
        self.tilt = config.tilt_center
        self.track_id = None
        self.last_seen = None
        self.last_center = None
        self.search_step = (0.0, 0.0)
        self.camera_ok = False
        self.output.set_led(True)

    def state(self, applied_request_id=None):
        with self.lock:
            ready = getattr(self.output, "motion_ready", True)
            return {
                "auto_enabled": self.enabled, "target_species": self.target,
                "mode": self.mode, "pan_deg": round(self.pan, 1) if ready else None,
                "tilt_deg": round(self.tilt, 1) if ready else None, "motion_ready": ready,
                "applied_request_id": applied_request_id, "track_id": self.track_id,
                "camera_ok": self.camera_ok,
            }

    def _forget_target(self):
        self.track_id = self.last_seen = self.last_center = None
        self.search_step = (0.0, 0.0)

    def _move(self, pan, tilt):
        pan = _clamp(pan, self.config.pan_bounds)
        tilt = _clamp(tilt, self.config.tilt_bounds)
        if (pan, tilt) != (self.pan, self.tilt):
            self.output.move(pan, tilt)
            self.pan, self.tilt = pan, tilt

    def _set(self, target, enabled):
        if enabled and not getattr(self.output, "motion_ready", True):
            raise ValueError("서보를 사용하려면 측정한 보정 파일을 지정해 주세요.")
        if target != self.target or enabled != self.enabled:
            self.output.set_led(not enabled)
            self.target, self.enabled = target, enabled
            self._forget_target()
            self.mode = "waiting" if enabled else "off"

    def set_tracking(self, species, enabled):
        if not isinstance(species, str) or species not in SPECIES or type(enabled) is not bool:
            raise ValueError("관심종과 자동 추적 설정을 확인해 주세요.")
        with self.lock:
            self._set(species, enabled)

    def command(self, action, payload):
        with self.lock:
            if action == "set_target":
                species = payload.get("species")
                if species is not None and (not isinstance(species, str) or species not in SPECIES):
                    raise ValueError("지원하는 관심종을 선택해 주세요.")
                self._set(species, self.enabled)
            elif action == "set_auto":
                enabled = payload.get("enabled")
                if type(enabled) is not bool:
                    raise ValueError("enabled는 참 또는 거짓이어야 해요.")
                self._set(self.target, enabled)
            elif action == "toggle_auto":
                self._set(self.target, not self.enabled)
            elif action == "move_camera":
                if not getattr(self.output, "motion_ready", True):
                    raise ValueError("서보를 사용하려면 측정한 보정 파일을 지정해 주세요.")
                direction = payload.get("direction")
                offsets = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
                if not isinstance(direction, str) or direction not in offsets:
                    raise ValueError("카메라 이동 방향을 확인해 주세요.")
                self._set(self.target, False)
                x, y = offsets[direction]
                self._move(self.pan + x * self.config.manual_step, self.tilt + y * self.config.manual_step)
            else:
                raise ValueError("지원하지 않는 제어 명령이에요.")

    def frame(self, now: float, detections: list[Detection] | None):
        with self.lock:
            if self.enabled and not getattr(self.output, "motion_ready", True):
                self._set(self.target, False)
            self.camera_ok = detections is not None
            if not self.camera_ok:
                if self.mode != "camera_error" and self.track_id is not None:
                    self.last_seen = now
                self.mode = "camera_error"
                return None
            if self.mode == "camera_error" and self.track_id is not None:
                self.last_seen = now
            if not self.enabled or self.target is None:
                self.mode = "waiting" if self.enabled else "off"
                return None

            candidates = [d for d in detections if d.species == self.target]
            same = next((d for d in candidates if d.track_id == self.track_id), None)
            if same is None and self.track_id is None:
                same = max(candidates, key=lambda d: (d.confidence, -d.track_id), default=None)
            if same is not None:
                return self._follow(same, now)
            if self.last_seen is None:
                self.mode = "waiting"
            elif now - self.last_seen < self.config.lost_seconds:
                self.mode = "occluded"
            elif now - self.last_seen < self.config.lost_seconds + self.config.search_seconds:
                self.mode = "searching"
                x, y = self.search_step
                self._move(self.pan + x, self.tilt + y)
            else:
                self._move(self.config.pan_center, self.config.tilt_center)
                self._forget_target()
                self.mode = "waiting"
            return None

    def _follow(self, detection, now):
        x, y = detection.center
        if self.last_center is not None:
            dx, dy = x - self.last_center[0], y - self.last_center[1]
            if abs(dx) + abs(dy) > 0.002:
                self.search_step = (_clamp(dx * 20, (-1, 1)), _clamp(dy * 20, (-1, 1)))
        self.last_center = (x, y)
        self.track_id, self.last_seen, self.mode = detection.track_id, now, "tracking"
        limit = self.config.max_step
        pan_delta = (x - 0.5) * self.config.gain if abs(x - 0.5) > self.config.dead_zone else 0
        tilt_delta = (y - 0.5) * self.config.gain if abs(y - 0.5) > self.config.dead_zone else 0
        self._move(self.pan + _clamp(pan_delta, (-limit, limit)), self.tilt + _clamp(tilt_delta, (-limit, limit)))
        return (self.track_id, self.pan, self.tilt)
