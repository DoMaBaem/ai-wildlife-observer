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
        pulses = (self.negative_us, self.home_us, self.positive_us)
        if not all(type(x) is int and 0 < x * 1000 < PERIOD_NS for x in pulses):
            raise ValueError("Fill in the three measured pulse widths in microseconds.")
        if not min(pulses[0], pulses[2]) < pulses[1] < max(pulses[0], pulses[2]):
            raise ValueError("The home pulse must be between the two endpoint pulses.")

    def pulse(self, angle):
        angle = max(self.negative_deg, min(angle, self.positive_deg))
        degrees, pulse = ((self.negative_deg, self.negative_us) if angle < 0
                          else (self.positive_deg, self.positive_us))
        return round(self.home_us + angle / degrees * (pulse - self.home_us))


def load_calibration(path):
    values = json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        axes = {name: Axis(**values[name]) for name in CHANNEL}
        settings = values.get("tracking", {})
        config = TrackingConfig(
            pan_center=0.0, tilt_center=0.0,
            pan_bounds=(axes["pan"].negative_deg, axes["pan"].positive_deg),
            tilt_bounds=(axes["tilt"].negative_deg, axes["tilt"].positive_deg),
            **settings,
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
            self.move(0, 0)
            self.resources = opening.pop_all()

    def move(self, pan, tilt):
        for name, angle in (("pan", pan), ("tilt", tilt)):
            self.outputs[name].pulse(self.axes[name].pulse(angle))

    def close(self):
        self.resources.close()
