from contextlib import ExitStack
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
from time import monotonic, sleep

from .control import TrackingConfig


CHANNEL = {"pan": 1, "tilt": 0}  # GPIO13 = PWM1, GPIO18 = PWM0.
PERIOD_NS = 20_000_000


def validate_pulses(negative, home, positive):
    if not all(type(value) is int and 0 < value * 1000 < PERIOD_NS
               for value in (negative, home, positive)):
        raise ValueError("Fill in the three measured pulse widths in microseconds.")
    if negative == positive or not min(negative, positive) <= home <= max(negative, positive):
        raise ValueError("The home pulse must be within two distinct endpoint pulses.")


@dataclass(frozen=True)
class Axis:
    negative_deg: float
    positive_deg: float
    negative_us: int
    home_us: int
    positive_us: int

    def __post_init__(self):
        if not all(type(x) in (int, float) and math.isfinite(x)
                   for x in (self.negative_deg, self.positive_deg)):
            raise ValueError("Both angular limits must be finite numbers.")
        if not self.negative_deg < 0 < self.positive_deg:
            raise ValueError("Use measured limits in degrees relative to home (0 degrees).")
        validate_pulses(self.negative_us, self.home_us, self.positive_us)
        if self.home_us in (self.negative_us, self.positive_us):
            raise ValueError("The home pulse must be between the two endpoint pulses.")

    @property
    def center(self):
        return 0.0

    @property
    def bounds(self):
        return self.negative_deg, self.positive_deg

    def pulse(self, angle):
        angle = max(self.negative_deg, min(angle, self.positive_deg))
        degrees, pulse = ((self.negative_deg, self.negative_us) if angle < 0
                          else (self.positive_deg, self.positive_us))
        return round(self.home_us + angle / degrees * (pulse - self.home_us))


@dataclass(frozen=True)
class PulseAxis:
    negative_us: int
    home_us: int
    positive_us: int

    def __post_init__(self):
        validate_pulses(self.negative_us, self.home_us, self.positive_us)

    @property
    def direction(self):
        # Controller coordinates increase to the right or down even if PWM decreases.
        return 1 if self.positive_us > self.negative_us else -1

    @property
    def center(self):
        return self.direction * self.home_us

    @property
    def bounds(self):
        return self.direction * self.negative_us, self.direction * self.positive_us

    def pulse(self, position):
        low, high = self.bounds
        return round(self.direction * max(low, min(position, high)))


def load_calibration(path):
    values = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(values, dict) or values.get("mode", "degrees") not in ("degrees", "pulse"):
        raise ValueError("Use a calibration object with mode 'degrees' or 'pulse'.")
    use_pulses = values.get("mode") == "pulse"
    try:
        axis_type = PulseAxis if use_pulses else Axis
        axes = {name: axis_type(**values[name]) for name in CHANNEL}
        pan, tilt = axes["pan"], axes["tilt"]
        tuning = {"gain": 100.0, "max_step": 25.0, "manual_step": 25.0} if use_pulses else {}
        settings = values.get("tracking", {})
        if not isinstance(settings, dict):
            raise TypeError("tracking must be an object")
        tuning.update(settings)
        tuning.pop("search_step", None)  # Accept calibration files from before stationary recovery.
        config = TrackingConfig(
            pan_center=pan.center, tilt_center=tilt.center,
            pan_bounds=pan.bounds, tilt_bounds=tilt.bounds,
            pulse_directions=(pan.direction, tilt.direction) if use_pulses else None,
            **tuning,
        )
    except (KeyError, TypeError) as error:
        raise ValueError("Invalid calibration file. Use deploy/pi/calibration.example.json.") from error
    shared = (config.gain, config.max_step, config.manual_step,
              config.lost_seconds, config.search_seconds, config.dead_zone)
    overrides = (config.pan_gain, config.tilt_gain, config.pan_max_step, config.tilt_max_step,
                 config.pan_dead_zone, config.tilt_dead_zone)
    numbers = (*shared, *(value for value in overrides if value is not None))
    if not all(type(value) in (int, float) and math.isfinite(value) and value >= 0 for value in numbers):
        raise ValueError("Tracking settings must be finite nonnegative numbers.")
    if any(value >= 0.5 for value in (config.dead_zone, config.pan_dead_zone, config.tilt_dead_zone)
           if value is not None):
        raise ValueError("dead_zone is a fraction of the image dimension and must be below 0.5.")
    return axes, config


def find_pwm_chip(override=None):
    if override:
        chip = Path(override)
        if int((chip / "npwm").read_text()) < 2:
            raise ValueError("This chip must expose PWM0 and PWM1.")
        return chip
    for chip in sorted(Path("/sys/class/pwm").glob("pwmchip*")):
        node = (chip / "device/of_node").resolve().name
        device = (chip / "device").resolve().name
        if node == "pwm@7e20c000" or device.endswith("20c000.pwm"):
            return chip
    raise RuntimeError("BCM2711 PWM controller not found. Check the pwm-2chan overlay or pass --pwm-chip.")


class PWMChannel:
    def __init__(self, chip, channel):
        self.chip = chip
        self.channel = channel
        self.path = chip / f"pwm{channel}"
        self.owned = False
        if not self.path.exists():
            (chip / "export").write_text(str(channel))
            self.owned = True
        try:
            deadline = monotonic() + 2
            # Group write access is granted after export by the GPIO udev rule.
            controls = ("enable", "period", "duty_cycle", "polarity")
            while not all(os.access(self.path / name, os.W_OK) for name in controls) and monotonic() < deadline:
                sleep(0.02)
            if (self.path / "enable").read_text().strip() == "1":
                raise RuntimeError(f"PWM{channel} is already in use.")
            if int((self.path / "duty_cycle").read_text()) > 0:
                self._write("duty_cycle", 0)
            self._write("period", PERIOD_NS)
            if (self.path / "polarity").read_text().strip() != "normal":
                self._write("polarity", "normal")
        except BaseException:
            if self.owned:
                (self.chip / "unexport").write_text(str(channel))
            raise
        self.started = False

    def _write(self, name, value):
        (self.path / name).write_text(str(value))

    def pulse(self, microseconds):
        if not 0 < microseconds * 1000 < PERIOD_NS:
            raise ValueError("Pulse width is outside the PWM period.")
        self._write("duty_cycle", round(microseconds * 1000))
        if not self.started:
            self._write("enable", 1)
            self.started = True

    def close(self):
        try:
            if self.started:
                self._write("enable", 0)
        finally:
            if self.owned:
                (self.chip / "unexport").write_text(str(self.channel))


class PanTilt:
    def __init__(self, axes, chip):
        self.axes = axes
        self.outputs = {}
        with ExitStack() as opening:
            for name, index in CHANNEL.items():
                output = PWMChannel(chip, index)
                opening.callback(output.close)
                self.outputs[name] = output
            self.move(axes["pan"].center, axes["tilt"].center)
            self.resources = opening.pop_all()

    def move(self, pan, tilt):
        for name, position in (("pan", pan), ("tilt", tilt)):
            self.outputs[name].pulse(self.axes[name].pulse(position))

    def close(self):
        self.resources.close()
