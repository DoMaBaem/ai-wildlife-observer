from contextlib import ExitStack
import logging
from time import monotonic, sleep

from .pwm import PanTilt, find_pwm_chip
from .vision import WildlifeDetector


LOG = logging.getLogger(__name__)


def htu_value(command, payload):
    if len(payload) != 3:
        raise ValueError("Incomplete HTU21D reading")
    high, low, checksum = payload
    crc = 0
    for byte in (high, low):
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ (0x31 if crc & 0x80 else 0)) & 0xff
    if crc != checksum or bool(low & 2) != (command == 0xF5):
        raise ValueError("Invalid HTU21D checksum or measurement type")
    fraction = ((high << 8 | low) & 0xfffc) / 65536
    if command == 0xF3:
        return round(-46.85 + 175.72 * fraction, 2)
    return round(max(0, min(100, -6 + 125 * fraction)), 2)


class EnvironmentSensors:
    def __init__(self, *, manual_light_cs=False):
        from smbus2 import SMBus, i2c_msg
        import spidev

        self.make_bus, self.messages = SMBus, i2c_msg
        self.make_spi = spidev.SpiDev
        self.bus = self.spi = None
        self.manual_light_cs = manual_light_cs
        self.select = None
        self.spi_resources = ExitStack()
        self.failed = set()

    def _htu(self, command):
        if self.bus is None:
            self.bus = self.make_bus(1)
        self.bus.i2c_rdwr(self.messages.write(0x40, [command]))
        sleep(0.055 if command == 0xF3 else 0.020)
        reading = self.messages.read(0x40, 3)
        self.bus.i2c_rdwr(reading)
        return htu_value(command, list(reading))

    def _light(self):
        if self.spi is None:
            dev = self.make_spi()
            with ExitStack() as opening:
                dev.open(0, 0)
                opening.callback(dev.close)
                dev.mode = 0
                dev.max_speed_hz = 250_000 if self.manual_light_cs else 500_000
                if self.manual_light_cs:
                    from gpiozero import OutputDevice
                    from gpiozero.exc import GPIOPinInUse

                    try:
                        select = opening.enter_context(OutputDevice(12, active_high=False, initial_value=False))
                    except GPIOPinInUse as error:
                        raise OSError("BCM12 is already in use. Check the SPI0 CS overlay.") from error
                    previous_no_cs = dev.no_cs
                    dev.no_cs = True
                    opening.callback(setattr, dev, "no_cs", previous_no_cs)
                    self.select = select
                self.spi_resources = opening.pop_all()
                self.spi = dev
        if self.select is not None:
            self.select.on()  # Active low for the complete three-byte transaction.
        try:
            _, high, low = self.spi.xfer2([0x01, 0xa0, 0x00])
        finally:
            if self.select is not None:
                self.select.off()
        if high & 0x10:
            raise ValueError("Invalid MCP3202 null bit. Check BCM12 chip select.")
        return ((high & 0x0f) << 8) | low

    def _read(self, label, read, *args):
        try:
            result = read(*args)
        except (OSError, ValueError) as error:
            if label not in self.failed:
                LOG.warning("%s: %s", label, error)
            self.failed.add(label)
            return None
        self.failed.discard(label)
        return result

    def sample(self):
        return (self._read("temperature", self._htu, 0xF3),
                self._read("humidity", self._htu, 0xF5),
                self._read("light", self._light))

    def close(self):
        try:
            self.spi_resources.close()
        finally:
            if self.bus is not None:
                self.bus.close()


class PiDevices:
    def __init__(self, model, axes=None, pwm_chip=None, *, manual_light_cs=False, rotate_180=False):
        from gpiozero import Button, LED
        from libcamera import Transform
        from picamera2 import Picamera2

        self.detector = WildlifeDetector(model)
        self.capture_job = None
        self.captured_at = None
        self.motion_ready = axes is not None
        with ExitStack() as opening:
            self.led = opening.enter_context(LED(6, initial_value=True))
            self.button = opening.enter_context(Button(21, pull_up=False, bounce_time=0.08))
            self.sensors = EnvironmentSensors(manual_light_cs=manual_light_cs)
            opening.callback(self.sensors.close)
            self.camera = Picamera2()
            opening.callback(self.camera.close)
            config = self.camera.create_video_configuration(main={"size": (640, 480), "format": "RGB888"},
                                                           transform=Transform(hflip=rotate_180, vflip=rotate_180),
                                                           controls={"FrameRate": 12.0}, queue=False)
            self.camera.configure(config)
            self.camera.start()
            self.servos = None
            if axes is not None:
                self.servos = PanTilt(axes, find_pwm_chip(pwm_chip))
                opening.callback(self.servos.close)
            self.resources = opening.pop_all()

    def start_preview_stream(self, publish):
        from picamera2.encoders import JpegEncoder
        from picamera2.outputs import Output

        class PreviewOutput(Output):
            def outputframe(self, frame, keyframe=True, timestamp=None, packet=None, audio=False):
                if self.recording and not audio:
                    publish(bytes(frame))

        encoder = JpegEncoder(num_threads=1, q=88, colour_subsampling="444")
        self.camera.start_encoder(encoder, PreviewOutput(), name="main")
        self.resources.callback(self.camera.stop_encoder, encoder)
        return True

    def set_led(self, on):
        self.led.value = on

    def move(self, pan_deg, tilt_deg):
        if self.servos is None:
            raise ValueError("서보 보정 파일을 지정해 주세요.")
        try:
            self.servos.move(pan_deg, tilt_deg)
        except OSError as error:
            self.motion_ready = False
            self.servos.close()
            raise ValueError("서보 PWM 출력을 확인한 뒤 앱을 다시 시작해 주세요.") from error

    def sample(self):
        return self.sensors.sample()

    def frame(self, state):
        if self.capture_job is None:
            self.capture_job = self.camera.capture_array("main", wait=False)
        try:
            # Keep one job outstanding even when the cable is disconnected.
            bgr = self.camera.wait(self.capture_job, timeout=2.0)
        except TimeoutError:
            return None
        except Exception:
            self.capture_job = None
            raise
        self.capture_job = None
        self.captured_at = monotonic()
        return self.detector.detect(bgr)

    def close(self):
        try:
            self.button.when_pressed = None
            if self.capture_job is not None:
                self.camera.cancel_all_and_flush()
        finally:
            self.resources.close()
