from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import Mock, call, patch

from observer.calibrate import main as calibrate, save_axis
from observer.control import TrackingConfig, TrackingControl
from observer.domain import Detection
from observer.pi_devices import EnvironmentSensors, PiDevices, htu_value
from observer.pwm import Axis, PWMChannel, PanTilt, load_calibration


class PiHardwareTest(unittest.TestCase):
    def test_calibration_waits_for_operator_and_records_two_home_returns(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cal.json"
            args = ["calibrate", "pan", "--start-us", "1500", "--min-us", "1480", "--max-us", "1520",
                    "--output", str(path)]
            with (patch("sys.argv", args), patch("observer.calibrate.PWMChannel") as pwm,
                  patch("observer.calibrate.find_pwm_chip"), patch("builtins.print")):
                with patch("builtins.input", return_value=""):
                    calibrate()
                pwm.assert_not_called()
                inputs = ["진행", "h", "-", "n", "r", "확인", "+", "p", "s", "r", "확인", "s", "2", "3"]
                with patch("builtins.input", side_effect=inputs):
                    calibrate()
            data = json.loads(path.read_text())
            self.assertEqual(data["pan"]["home_us"], 1500)
            self.assertEqual(data["home_return"]["pan"], {"from_negative": True, "from_positive": True})

    def test_reversed_pulse_clamping_and_calibration_round_trip(self):
        pan = Axis(-50, 75, 1850, 1500, 800)
        tilt = Axis(-20, 40, 1200, 1440, 1880)
        self.assertEqual([pan.pulse(d) for d in (-60, -25, 0, 37.5, 90)],
                         [1850, 1675, 1500, 1150, 800])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "calibration.json"
            save_axis(path, "pan", pan)
            with self.assertRaises(ValueError):
                load_calibration(path)
            save_axis(path, "tilt", tilt)
            axes, config = load_calibration(path)
            self.assertEqual(axes, {"pan": pan, "tilt": tilt})
            self.assertEqual(config.pan_bounds, (-50, 75))
            self.assertEqual(config.tilt_center, 0)
            with self.assertRaises(ValueError):
                Axis(-20, 40, 1200, 1600, 1500)

    def test_disabled_pwm_claims_only_its_channel_and_rejects_busy_channel(self):
        with TemporaryDirectory() as folder:
            chip = Path(folder)
            node = chip / "pwm1"
            node.mkdir()
            for name, value in {"enable": "0", "period": "0", "duty_cycle": "0",
                                "polarity": "normal"}.items():
                (node / name).write_text(value)
            with (patch("observer.pwm.os.access", side_effect=[False, True, True, True, True]),
                  patch("observer.pwm.sleep") as wait_for_access):
                channel = PWMChannel(chip, 1)
            wait_for_access.assert_called_once_with(0.02)
            channel.pulse(1475)
            self.assertEqual((node / "period").read_text(), "20000000")
            self.assertEqual((node / "duty_cycle").read_text(), "1475000")
            with self.assertRaises(RuntimeError):
                PWMChannel(chip, 1)
            self.assertEqual((node / "enable").read_text(), "1")
            channel.close()
            self.assertEqual((node / "enable").read_text(), "0")

    def test_pulse_calibration_keeps_tilt_in_range_and_holds_the_last_tracked_position(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "calibration.json"
            path.write_text(json.dumps({
                "mode": "pulse",
                "pan": {"negative_us": 2100, "home_us": 1725, "positive_us": 1350},
                "tilt": {"negative_us": 2375, "home_us": 2375, "positive_us": 2100},
            }))
            axes, config = load_calibration(path)
        pan, tilt = Mock(), Mock()
        with patch("observer.pwm.PWMChannel", side_effect=[pan, tilt]):
            servos = PanTilt(axes, None)
        self.addCleanup(servos.close)
        output = Mock(motion_ready=True)
        output.move.side_effect = servos.move
        control = TrackingControl(output, config, interest_species=("Domestic Cat",))
        pan.pulse.assert_called_once_with(1725)
        tilt.pulse.assert_called_once_with(2375)
        control.command("move_camera", {"direction": "up"})
        output.move.assert_not_called()
        for _ in range(15):
            control.command("move_camera", {"direction": "down"})
        self.assertEqual(control.state()["tilt_us"], 2100)
        self.assertIsNone(control.state()["tilt_deg"])
        self.assertTrue(all(2100 <= call.args[0] <= 2375 for call in tilt.pulse.call_args_list))
        control.command("toggle_auto", {})
        control.frame(1.0, [Detection(1, "Domestic Cat", .9, (.4, .05, .6, .25))])
        tracked_tilt = control.state()["tilt_us"]
        self.assertGreater(tracked_tilt, 2100)
        control.frame(5.0, [])
        self.assertEqual(control.state()["mode"], "waiting")
        self.assertEqual(control.state()["tilt_us"], tracked_tilt)
        tilt.pulse.assert_called_with(tracked_tilt)
        control.command("toggle_auto", {})
        self.assertEqual(output.set_led.call_args_list, [call(True), call(False), call(True)])

        control.command("move_camera", {"direction": "left"})
        control.command("move_camera", {"direction": "down"})
        control.command("toggle_auto", {})
        control.command("move_camera", {"direction": "home"})
        pan.pulse.assert_called_with(1725)
        tilt.pulse.assert_called_with(2375)
        self.assertTrue(control.state()["auto_enabled"])
        self.assertEqual(control.state()["interest_species"], ["Domestic Cat"])
        output.set_led.assert_called_with(False)
        output.move.reset_mock()
        control.command("move_camera", {"direction": "home"})
        output.move.assert_not_called()

    def test_htu_crc_measurement_bits_and_missing_fields(self):
        def payload(word):
            remainder = word << 8
            for bit in range(23, 7, -1):
                if remainder & (1 << bit):
                    remainder ^= 0x131 << (bit - 8)
            return [word >> 8, word & 255, remainder]

        self.assertEqual(htu_value(0xF3, payload(0x6800)), 24.54)
        with self.assertRaises(ValueError):
            htu_value(0xF3, payload(0x6802))
        humidity = payload(0x6802)
        self.assertEqual(htu_value(0xF5, humidity), 44.78)
        humidity[2] ^= 1
        with self.assertRaises(ValueError):
            htu_value(0xF5, humidity)
        spi = Mock()
        spi.xfer2.return_value = [0, 0x0a, 0xbc]
        sensors = EnvironmentSensors.__new__(EnvironmentSensors)
        sensors.spi = spi
        sensors.select = None
        sensors.failed = set()
        sensors._htu = Mock(side_effect=[OSError("NACK"), 54.5])
        self.assertEqual(sensors.sample(), (None, 54.5, 2748))
        spi.xfer2.assert_called_once_with([1, 160, 0])

    def test_manual_select_is_released_even_on_failed_transfer(self):
        sensors = EnvironmentSensors.__new__(EnvironmentSensors)
        pins = Mock()
        sensors.select, sensors.spi = pins.select, pins.spi
        pins.spi.xfer2.side_effect = [[0, 0x09, 0x23], OSError("SPI transfer"), [0, 0x10, 0]]
        self.assertEqual(sensors._light(), 0x923)
        with self.assertRaises(OSError):
            sensors._light()
        with self.assertRaisesRegex(ValueError, "null bit"):
            sensors._light()
        self.assertEqual([call[0] for call in pins.mock_calls],
                         ["select.on", "spi.xfer2", "select.off"] * 3)

    def test_capture_timeout_keeps_single_job_until_frame_arrives(self):
        devices = PiDevices.__new__(PiDevices)
        devices.camera = Mock()
        devices.capture_job = None
        devices.detector = Mock()
        frame = object()
        devices.camera.wait.side_effect = [TimeoutError(), frame]
        self.assertIsNone(devices.frame({}))
        self.assertIsNotNone(devices.frame({}))
        devices.camera.capture_array.assert_called_once_with("main", wait=False)
        devices.detector.detect.assert_called_once_with(frame)
        self.assertIsNone(devices.capture_job)

    def test_no_calibration_preserves_observation_and_button_off(self):
        pins = Mock(motion_ready=False)
        control = TrackingControl(pins, TrackingConfig())
        control.frame(1.0, [])
        self.assertTrue(control.state()["camera_ok"])
        self.assertIsNone(control.state()["pan_deg"])
        for action, args in [("toggle_auto", {}), ("move_camera", {"direction": "left"}),
                             ("move_camera", {"direction": "home"})]:
            with self.assertRaises(ValueError):
                control.command(action, args)
        pins.move.assert_not_called()
        pins.set_led.assert_called_once_with(True)
