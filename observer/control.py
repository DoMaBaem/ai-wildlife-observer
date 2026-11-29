from dataclasses import dataclass
from threading import RLock
from time import monotonic

from .domain import Detection, MotionOutput, SPECIES


MANUAL_HOLD_SECONDS = 2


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
    pan_gain: float | None = None
    tilt_gain: float | None = None
    pan_dead_zone: float | None = None
    tilt_dead_zone: float | None = None
    pan_max_step: float | None = None
    tilt_max_step: float | None = None
    search_step: float = 1.0
    pulse_directions: tuple[int, int] | None = None

    def correction(self, offset, axis):
        gain = getattr(self, f"{axis}_gain")
        dead_zone = getattr(self, f"{axis}_dead_zone")
        max_step = getattr(self, f"{axis}_max_step")
        if abs(offset) <= (self.dead_zone if dead_zone is None else dead_zone):
            return 0.0
        limit = self.max_step if max_step is None else max_step
        return _clamp(offset * (self.gain if gain is None else gain), (-limit, limit))


def _clamp(value, limits):
    return max(limits[0], min(value, limits[1]))


class TrackingControl:
    def __init__(self, output: MotionOutput, config: TrackingConfig, *, interest_species=(), save_interest_species=None):
        self.output = output
        self.config = config
        self.lock = RLock()
        self.targets = tuple(interest_species)
        self.save_interest_species = save_interest_species
        self.enabled = False
        self.mode = "off"
        self.pan = config.pan_center
        self.tilt = config.tilt_center
        self.return_position = (self.pan, self.tilt)
        self.manual_until = 0.0
        self.track_id = None
        self.tracked_species = None
        self.last_seen = None
        self.last_center = None
        self.last_box = None
        self.other_ids = set()
        self.search_step = (0.0, 0.0)
        self.camera_ok = False
        self.output.set_led(True)

    def state(self, applied_request_id=None):
        with self.lock:
            ready = getattr(self.output, "motion_ready", True)
            state = {
                "auto_enabled": self.enabled, "target_species": self.targets[0] if self.targets else None,
                "interest_species": list(self.targets), "tracked_species": self.tracked_species,
                "mode": self.mode, "pan_deg": None, "tilt_deg": None, "motion_ready": ready,
                "applied_request_id": applied_request_id, "track_id": self.track_id,
                "camera_ok": self.camera_ok,
            }
            if self.config.pulse_directions is not None:
                pan_direction, tilt_direction = self.config.pulse_directions
                state["pan_us"] = round(self.pan * pan_direction) if ready else None
                state["tilt_us"] = round(self.tilt * tilt_direction) if ready else None
            elif ready:
                state.update(pan_deg=round(self.pan, 1), tilt_deg=round(self.tilt, 1))
            return state

    def _forget_target(self):
        self.track_id = self.last_seen = self.last_center = None
        self.tracked_species = None
        self.last_box = None
        self.other_ids.clear()
        self.search_step = (0.0, 0.0)

    def _move(self, pan, tilt):
        pan = _clamp(pan, self.config.pan_bounds)
        tilt = _clamp(tilt, self.config.tilt_bounds)
        if (pan, tilt) != (self.pan, self.tilt):
            self.output.move(pan, tilt)
            self.pan, self.tilt = pan, tilt

    def _set(self, targets, enabled):
        if enabled and not getattr(self.output, "motion_ready", True):
            raise ValueError("서보를 사용하려면 측정한 보정 파일을 지정해 주세요.")
        enabled_changed = enabled != self.enabled
        targets_changed = targets != self.targets
        if enabled_changed:
            self.output.set_led(not enabled)
        try:
            if targets_changed and self.save_interest_species is not None:
                self.save_interest_species(targets)
        except Exception:
            if enabled_changed:
                self.output.set_led(not self.enabled)
            raise
        self.targets, self.enabled = targets, enabled
        if enabled_changed:
            self.manual_until = 0.0
        if enabled_changed or targets_changed and self.tracked_species not in targets:
            self._forget_target()
            self.mode = "waiting" if enabled else "off"

    def add_interest_species(self, species):
        if not species or any(not isinstance(name, str) or name not in SPECIES for name in species):
            raise ValueError("지원하는 관심종을 선택해 주세요.")
        with self.lock:
            self._set(tuple(dict.fromkeys((*self.targets, *species))), self.enabled)

    def remove_interest_species(self, species, *, stop_tracking=False):
        if not species or any(not isinstance(name, str) or name not in SPECIES for name in species):
            raise ValueError("지원하는 관심종을 선택해 주세요.")
        with self.lock:
            removed = tuple(name for name in self.targets if name in species)
            self._set(tuple(name for name in self.targets if name not in species), self.enabled and not stop_tracking)
            return removed

    def update_interest_species(self, add, remove):
        if (not add or not remove or any(not isinstance(name, str) or name not in SPECIES for name in (*add, *remove))
                or set(add) & set(remove)):
            raise ValueError("추가할 종과 뺄 종을 각각 지정해 주세요.")
        with self.lock:
            added = tuple(name for name in dict.fromkeys(add) if name not in self.targets)
            removed = tuple(name for name in self.targets if name in remove)
            kept = tuple(name for name in self.targets if name not in remove)
            self._set(kept + added, self.enabled)
            return added, removed

    def set_tracking(self, species, enabled):
        if not isinstance(species, str) or species not in SPECIES or type(enabled) is not bool:
            raise ValueError("관심종과 자동 추적 설정을 확인해 주세요.")
        with self.lock:
            targets = tuple(dict.fromkeys((*self.targets, species))) if enabled else self.targets
            self._set(targets, enabled)

    def command(self, action, payload):
        with self.lock:
            if action == "set_target":
                species = payload.get("species")
                if species is not None and (not isinstance(species, str) or species not in SPECIES):
                    raise ValueError("지원하는 관심종을 선택해 주세요.")
                self._set((species,) if species is not None else (), self.enabled)
            elif action == "set_auto":
                enabled = payload.get("enabled")
                if type(enabled) is not bool:
                    raise ValueError("enabled는 참 또는 거짓이어야 해요.")
                self._set(self.targets, enabled)
            elif action == "toggle_auto":
                self._set(self.targets, not self.enabled)
            elif action == "move_camera":
                if not getattr(self.output, "motion_ready", True):
                    raise ValueError("서보를 사용하려면 측정한 보정 파일을 지정해 주세요.")
                direction = payload.get("direction")
                step = self.config.manual_step
                positions = {
                    "left": (self.pan - step, self.tilt), "right": (self.pan + step, self.tilt),
                    "up": (self.pan, self.tilt - step), "down": (self.pan, self.tilt + step),
                    "home": (self.config.pan_center, self.config.tilt_center),
                }
                if not isinstance(direction, str) or direction not in positions:
                    raise ValueError("카메라 이동 방향을 확인해 주세요.")
                self._move(*positions[direction])
                self.return_position = (self.pan, self.tilt)
                if self.enabled:
                    self._forget_target()
                    self.manual_until = monotonic() + MANUAL_HOLD_SECONDS
                    self.mode = "manual"
            else:
                raise ValueError("지원하지 않는 제어 명령이에요.")

    def frame(self, now: float, detections: list[Detection] | None):
        with self.lock:
            if self.enabled and not getattr(self.output, "motion_ready", True):
                self._set(self.targets, False)
            self.camera_ok = detections is not None
            if not self.camera_ok:
                if self.mode != "camera_error" and self.track_id is not None:
                    self.last_seen = now
                self.mode = "camera_error"
                return None
            if self.mode == "camera_error" and self.track_id is not None:
                self.last_seen = now
            if not self.enabled or not self.targets:
                self.mode = "waiting" if self.enabled else "off"
                return None
            if now < self.manual_until:
                self.mode = "manual"
                return None

            candidates = [d for d in detections if d.species in self.targets]
            same = next((d for d in candidates if d.track_id == self.track_id and d.species == self.tracked_species), None)
            if same is None and self.track_id is None:
                same = max(candidates, key=lambda d: (d.confidence, -d.track_id), default=None)
            if same is None and self.last_seen is not None:
                elapsed = now - self.last_seen
                if self.config.lost_seconds <= elapsed < self.config.lost_seconds + self.config.search_seconds:
                    same = self._reacquire(candidates)
            if same is not None:
                self.other_ids.update(d.track_id for d in candidates if d.track_id != same.track_id)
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
                self._move(*self.return_position)
                self._forget_target()
                self.mode = "waiting"
            return None

    def _reacquire(self, candidates):
        # A new ByteTrack ID alone cannot confirm the identity of a returning animal.
        left, top, right, bottom = self.last_box
        width, height = right - left, bottom - top
        possible = []
        for candidate in candidates:
            if candidate.species != self.tracked_species or candidate.track_id in self.other_ids:
                continue
            x, y = candidate.center
            if (x - self.last_center[0]) ** 2 + (y - self.last_center[1]) ** 2 > 0.12 ** 2:
                continue
            candidate_left, candidate_top, candidate_right, candidate_bottom = candidate.box
            candidate_width = candidate_right - candidate_left
            candidate_height = candidate_bottom - candidate_top
            if (0 < width / 2 <= candidate_width <= 2 * width
                    and 0 < height / 2 <= candidate_height <= 2 * height):
                possible.append(candidate)
        return possible[0] if len(possible) == 1 else None

    def _follow(self, detection, now):
        x, y = detection.center
        if self.last_center is not None:
            dx, dy = x - self.last_center[0], y - self.last_center[1]
            if abs(dx) + abs(dy) > 0.002:
                step = self.config.search_step
                self.search_step = (_clamp(dx * 20, (-1, 1)) * step, _clamp(dy * 20, (-1, 1)) * step)
        self.last_center = (x, y)
        self.last_box = detection.box
        self.track_id, self.last_seen, self.mode = detection.track_id, now, "tracking"
        self.tracked_species = detection.species
        self._move(self.pan + self.config.correction(x - 0.5, "pan"),
                   self.tilt + self.config.correction(y - 0.5, "tilt"))
        return (self.track_id, self.pan, self.tilt)
