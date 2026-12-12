from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from observer.agent import ObservationAgent
from observer.control import TrackingConfig, TrackingControl
from observer.domain import Detection
from observer.runtime import DemoDevices, Observer
from observer.store import Store


CAT = "Domestic Cat"
RACCOON = "Northern Raccoon"
FIXTURE = Path(__file__).resolve().parents[1] / "static" / "demo-scene.jpg"
AT = datetime(2026, 8, 3, 15, 1, tzinfo=timezone.utc)


def cat(track_id=1, confidence=0.9, center=0.7):
    return Detection(track_id, CAT, confidence, (center - 0.1, 0.4, center + 0.1, 0.6))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(Path(self.directory.name))

    def test_existing_tracking_rows_survive_pulse_storage_migration(self):
        day = (AT + timedelta(hours=9)).date()
        self.store.record_frame("angle-run", AT, [cat(1)], b"", (1, 90, 80))
        with self.store.connect() as db:
            db.execute("ALTER TABLE auto_tracking_details DROP COLUMN pan_us")
            db.execute("ALTER TABLE auto_tracking_details DROP COLUMN tilt_us")

        self.store = Store(Path(self.directory.name))
        later = AT + timedelta(seconds=1)
        self.store.record_frame("pulse-run", later, [cat(2)], b"", (2, 1725, 2375), use_pulses=True)
        newer, older = self.store.observations(day, CAT)
        self.assertEqual((older["pan_deg"], older["tilt_deg"], older["pan_us"], older["tilt_us"]),
                         (90, 80, None, None))
        self.assertEqual((newer["pan_deg"], newer["tilt_deg"], newer["pan_us"], newer["tilt_us"]),
                         (None, None, 1725, 2375))

    def test_rejected_event_keeps_photo_and_is_excluded_from_counts(self):
        self.store.record_frame("demo", AT, [cat(), cat(2)], FIXTURE.read_bytes(), None)
        day = (AT + timedelta(hours=9)).date()
        with self.store.connect() as db:
            db.execute("INSERT INTO rejected_observations SELECT observation_events_id, ? "
                       "FROM observation_events WHERE track_id = 1", ("lens obscured",))
        self.store.record_frame("demo", AT + timedelta(seconds=1), [cat()], b"", (1, 90, 90))
        self.assertEqual([row["track_id"] for row in self.store.observations(day, CAT)], [2])
        self.assertEqual(self.store.daily_summary(day, CAT)["count"], 1)
        self.assertTrue((self.store.photos / "demo-1.jpg").is_file())
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM observation_events").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM auto_tracking_details").fetchone()[0], 0)

    def test_off_then_on_creates_one_observation_and_one_tracking_row(self):
        self.store.add_sample(AT - timedelta(seconds=20), 25, 61, 1200)
        self.store.add_sample(AT + timedelta(seconds=20), 30, 63, 1400)
        self.store.set_alert(CAT, True)
        jpeg = FIXTURE.read_bytes()
        events = self.store.record_frame("demo", AT, [cat(), cat(2)], jpeg, None)
        self.assertEqual(len(events), 2)
        day = (AT + timedelta(hours=9)).date()
        self.assertTrue(all(row["first_tracked_at"] is None for row in self.store.observations(day, CAT)))
        first = AT + timedelta(seconds=1)
        later = AT + timedelta(seconds=2)
        self.assertEqual(self.store.record_frame("demo", first, [cat()], jpeg, (1, 93, 90)), [])
        self.store.record_frame("demo", later, [cat()], jpeg, (1, 94, 91))
        rows = self.store.observations(day, CAT)
        tracked = next(row for row in rows if row["track_id"] == 1)
        self.assertEqual(len(rows), 2)
        self.assertEqual(tracked["temperature_c"], 25)
        self.assertEqual(tracked["pan_deg"], 94)
        self.assertEqual(datetime.fromisoformat(tracked["first_tracked_at"]), first)
        self.assertEqual(datetime.fromisoformat(tracked["last_seen_at"]), later)

    def test_history_uses_kst_buckets_and_ignores_missing_values(self):
        self.store.add_sample(AT - timedelta(minutes=2), 20, None, 0)
        self.store.add_sample(AT, 24, 50, None)
        self.store.add_sample(AT + timedelta(minutes=2), 28, None, 4095)
        today = (AT + timedelta(hours=9)).date()
        daily = self.store.sensor_history("day", today)
        self.assertEqual(len(daily), 30)
        self.assertEqual(daily[-1]["temperature_c"], {"avg": 26, "min": 24, "max": 28})
        self.assertEqual(daily[-1]["humidity_pct"]["avg"], 50)
        self.assertIsNone(daily[-3]["temperature_c"]["avg"])
        self.assertEqual(self.store.sensor_history("week", today)[-1]["start"], "2026-08-03")
        self.assertEqual(self.store.sensor_history("month", today)[-1]["start"], "2026-08-01")

    def test_conditional_alert_requires_existing_observation(self):
        agent = ObservationAgent(self.store, lambda *_: None)
        prompt = "2026-08-04 Domestic Cat이 나왔으면 다음에 나타날 때 알려줘"
        reply = agent.request(prompt)
        self.assertEqual([call["name"] for call in reply["calls"]], ["get_daily_summary"])
        self.assertEqual(self.store.alerts(), [])
        self.store.record_frame("demo", AT, [cat()], b"", None)
        reply = agent.request(prompt)
        self.assertEqual([call["name"] for call in reply["calls"]], ["get_daily_summary", "set_alert"])
        self.assertEqual(self.store.alerts(), [CAT])
        self.assertIsNone(self.store.daily_summary(AT.date(), CAT)["last_seen_at"])


class ControlTest(unittest.TestCase):
    def test_tracking_switch_gates_appearance_alerts_but_keeps_recording(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory))
            devices = DemoDevices(FIXTURE)
            observer = Observer(store, devices)
            notices = []
            observer.publish = lambda topic, event: notices.append(event) if topic == "appearance" else None
            store.set_alert(CAT, True)
            store.set_alert(RACCOON, True)
            observer.agent_set_target(CAT)

            def frame(*detections):
                def capture(state):
                    observer.stopping.set()
                    return devices.scene.copy(), list(detections)
                devices.frame = capture
                observer.stopping.clear()
                observer._camera_loop()

            frame(cat(1))
            observer.agent_tracking(CAT, True)
            frame(cat(1))
            frame(cat(2), Detection(3, RACCOON, 0.9, (0.1, 0.2, 0.3, 0.4)))
            frame(cat(2))
            observer.command({"request_id": "off", "action": "set_auto", "enabled": False})
            frame(cat(4))
            observer.agent_tracking(CAT, True)
            frame(cat(4), cat(5))
            self.assertEqual([e["species"] for e in notices], [CAT, CAT])
            self.assertEqual(list(observer.appearances), notices)
            with store.connect() as db:
                recorded = dict(db.execute("SELECT track_id, observation_events_id FROM observation_events"))
            self.assertEqual(set(recorded), {1, 2, 3, 4, 5})
            self.assertEqual([e["event_id"] for e in notices], [recorded[2], recorded[5]])


    def test_tracking_keeps_id_and_holds_position_after_loss(self):
        output = DemoDevices(FIXTURE)
        control = TrackingControl(output, TrackingConfig(lost_seconds=1, search_seconds=2))
        self.assertTrue(output.led)
        control.set_tracking(CAT, True)
        self.assertFalse(output.led)
        control.frame(0, [cat(1), cat(2, 0.8)])
        control.frame(0.2, [cat(1, 0.5, 0.76), cat(2, 0.99)])
        self.assertEqual(control.state()["track_id"], 1)
        position = (control.pan, control.tilt)
        control.frame(0.4, [])
        self.assertEqual(control.state()["mode"], "occluded")
        control.frame(1.4, [])
        self.assertEqual(control.state()["mode"], "searching")
        control.frame(3.4, [])
        self.assertEqual(control.state()["mode"], "waiting")
        self.assertEqual((control.pan, control.tilt), position)

    def test_duplicate_mqtt_request_does_not_move_again(self):
        with TemporaryDirectory() as folder:
            observer = Observer(Store(Path(folder)), DemoDevices(FIXTURE))
            observer.agent_tracking(CAT, True)
            cmd = {"request_id": "retry", "action": "move_camera", "direction": "right"}
            first = observer.command(cmd)
            self.assertEqual(observer.command(cmd), first)
            self.assertEqual(first["pan_deg"], 96)
            self.assertEqual(first["applied_request_id"], "retry")
            self.assertTrue(first["auto_enabled"])
            self.assertFalse(observer.devices.led)


if __name__ == "__main__":
    unittest.main()
