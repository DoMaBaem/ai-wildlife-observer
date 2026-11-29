import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from observer.control import TrackingConfig, TrackingControl
from observer.domain import Detection
from observer.pwm import load_calibration


def animal(track_id, x=0.65, y=0.5, size=0.16, confidence=0.8, species="Domestic Cat"):
    half = size / 2
    return Detection(track_id, species, confidence, (x - half, y - half, x + half, y + half))


class TrackingRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.control = TrackingControl(Mock(), TrackingConfig(lost_seconds=1, search_seconds=2))
        self.control.set_tracking("Domestic Cat", True)

    def test_matching_original_id_has_priority_and_early_replacement_waits(self):
        self.control.frame(0, [animal(2)])
        self.assertIsNone(self.control.frame(0.4, [animal(3)]))
        self.assertEqual(self.control.mode, "occluded")
        result = self.control.frame(1.2, [animal(3, confidence=0.99), animal(2)])
        self.assertEqual(result[0], 2)

    def test_recovers_one_nearby_replacement_without_homing(self):
        self.control.frame(0, [animal(2)])
        self.control.frame(0.4, [])
        result = self.control.frame(1.2, [animal(4, x=0.7), animal(5, x=0.25), animal(6, species="Dog")])
        self.assertEqual(result[0], 4)
        self.assertEqual(self.control.mode, "tracking")
        self.assertNotEqual(self.control.pan, self.control.config.pan_center)

    def test_other_interest_species_waits_until_current_track_ends(self):
        cat = animal(2, confidence=0.8)
        bobcat = animal(3, confidence=0.99, species="Bobcat")
        self.assertEqual(self.control.frame(0, [cat])[0], 2)
        self.control.add_interest_species(("Bobcat", "Domestic Cat"))
        self.assertEqual(self.control.state()["interest_species"], ["Domestic Cat", "Bobcat"])
        self.assertEqual(self.control.frame(0.2, [bobcat, cat])[0], 2)
        self.assertIsNone(self.control.frame(1.4, [bobcat]))
        self.assertEqual(self.control.mode, "searching")
        self.assertIsNone(self.control.frame(3.3, [bobcat]))
        self.assertEqual(self.control.frame(3.4, [bobcat])[0], 3)
        self.assertEqual(self.control.state()["tracked_species"], "Bobcat")

    def test_known_competitor_ambiguous_and_wrong_size_candidates_do_not_take_over(self):
        self.control.frame(0, [animal(2, confidence=0.99), animal(3)])
        self.control.frame(0.2, [animal(2)])
        position = (self.control.pan, self.control.tilt)
        self.control.frame(1.3, [animal(3), animal(4, size=0.04), animal(5, x=0.1)])
        self.assertEqual(self.control.track_id, 2)
        self.assertEqual(self.control.mode, "searching")
        self.control.frame(1.5, [animal(6), animal(7)])
        self.assertEqual(self.control.track_id, 2)
        self.assertIsNone(self.control.frame(3.3, [animal(6)]))
        self.assertEqual(self.control.mode, "waiting")
        self.assertEqual((self.control.pan, self.control.tilt), position)

    def test_manual_move_keeps_tracking_enabled_and_loss_holds_the_tracked_position(self):
        with patch("observer.control.monotonic", return_value=0):
            self.control.command("move_camera", {"direction": "right"})
            self.control.command("move_camera", {"direction": "down"})
        pose = (self.control.pan, self.control.tilt)
        self.assertEqual(pose, (96, 96))
        detection = animal(2, x=0.8, y=0.8)
        self.assertIsNone(self.control.frame(1.9, [detection]))
        self.assertEqual(self.control.mode, "manual")
        self.assertTrue(self.control.enabled)
        self.control.output.set_led.assert_called_with(False)
        self.assertEqual((self.control.pan, self.control.tilt), pose)
        self.assertEqual(self.control.frame(2, [detection])[0], 2)
        self.control.frame(2.3, [animal(2, x=0.9, y=0.7)])
        tracked_position = (self.control.pan, self.control.tilt)
        self.assertNotEqual(tracked_position, pose)
        self.control.output.move.reset_mock()
        self.control.frame(2.7, [])
        self.assertEqual(self.control.mode, "occluded")
        self.control.frame(3.4, [])
        self.assertEqual(self.control.mode, "searching")
        self.control.frame(5.4, [])
        self.assertEqual((self.control.pan, self.control.tilt), tracked_position)
        self.assertEqual(self.control.mode, "waiting")
        self.assertTrue(self.control.enabled)
        self.control.output.move.assert_not_called()

        self.control.command("move_camera", {"direction": "home"})
        self.assertEqual((self.control.pan, self.control.tilt), (90, 90))
        self.assertTrue(self.control.enabled)

    def test_enable_from_manual_position_starts_tracking_and_holds_last_pose_on_loss(self):
        self.control.set_tracking("Domestic Cat", False)
        self.control.command("move_camera", {"direction": "left"})
        pose = (self.control.pan, self.control.tilt)
        self.control.set_tracking("Domestic Cat", True)
        self.assertEqual(self.control.frame(0, [animal(1)])[0], 1)
        tracked_position = (self.control.pan, self.control.tilt)
        self.assertNotEqual(tracked_position, pose)
        self.control.frame(4, [])
        self.assertEqual((self.control.pan, self.control.tilt), tracked_position)

    def test_axis_overrides_and_legacy_calibration(self):
        axis = dict(negative_deg=-30, positive_deg=30, negative_us=1000, home_us=1500, positive_us=2000)
        settings = {"gain": 8, "max_step": 3, "dead_zone": 0.01, "search_step": 2}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "calibration.json"

            def read_config():
                path.write_text(json.dumps({"pan": axis, "tilt": axis, "tracking": settings}))
                return load_calibration(path)[1]

            legacy = read_config()
            self.assertEqual(legacy.correction(0.2, "pan"), legacy.correction(0.2, "tilt"))
            settings.update(pan_gain=20, pan_max_step=2, tilt_dead_zone=0.25)
            control = TrackingControl(Mock(), read_config())
            control.set_tracking("Domestic Cat", True)
            control.frame(0, [animal(1, x=0.7, y=0.7)])
            self.assertEqual((control.pan, control.tilt), (2, 0))
            settings["pan_max_step"] = 0
            self.assertEqual(read_config().correction(0.2, "pan"), 0)
            for field, invalid in (("pan_gain", -1), ("tilt_dead_zone", 0.5), ("pan_max_step", False)):
                with self.subTest(field=field):
                    prior = settings.get(field)
                    settings[field] = invalid
                    with self.assertRaises(ValueError):
                        read_config()
                    settings[field] = prior


if __name__ == "__main__":
    unittest.main()
