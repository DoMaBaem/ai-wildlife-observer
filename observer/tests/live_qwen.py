"""Live HTTP tool-calling tests. Start deploy/pi/run-qwen.sh, then run this module."""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from observer.domain import Detection, KST
from observer.runtime import DemoDevices, Observer
from observer.store import Store
from observer.web import create_app


CAT = "Domestic Cat"
AT = datetime(2026, 8, 4, 14, 30, tzinfo=KST)
CONDITIONAL = "2026-08-04 Domestic Cat이 나왔으면 다음에 나타날 때 알려줘."


class LiveQwenTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name))
        self.tracking = []
        self.targets = []
        observer = SimpleNamespace(store=self.store, agent_tracking=self.track, agent_set_target=self.targets.append,
                                   agent_remove_interest_species=tuple, agent_update_interest_species=None)
        self.client = create_app(observer, llama_url="http://127.0.0.1:8081").test_client()

    def track(self, species, enabled):
        self.tracking.append((species, enabled))

    def record(self, species, track_id):
        detection = Detection(track_id, species, 0.9, (0.2, 0.2, 0.5, 0.5))
        self.store.record_frame("live-qwen-test", AT, [detection], b"", None)

    def ask(self, prompt, expected_tools):
        response = self.client.post("/api/agent", json={"message": prompt})
        result = response.get_json()
        print(f"{prompt} → {result}", flush=True)
        self.assertEqual(response.status_code, 200, result)
        self.assertEqual(result["provider"], "qwen")
        self.assertTrue(result["answer"])
        calls = result["calls"]
        self.assertEqual([call["name"] for call in calls], expected_tools)
        for call in calls:
            self.assertNotIn("error", call["result"])
        return calls

    def check_summary(self, call, count):
        result = call["result"]
        self.assertEqual(result["date"], AT.date().isoformat())
        self.assertEqual(result["species"], CAT)
        self.assertEqual(result["count"], count)

    def test_daily_summary(self):
        self.record(CAT, 1)
        self.record(CAT, 2)
        self.record("Bird", 3)
        calls = self.ask("2026-08-04 Domestic Cat 출현 횟수를 조회해 줘.", ["get_daily_summary"])
        self.check_summary(calls[0], 2)
        self.assertEqual(self.tracking, [])
        self.assertEqual(self.store.alerts(), [])

    def test_no_matching_observation_leaves_alert_off(self):
        self.record("Bird", 1)
        calls = self.ask(CONDITIONAL, ["get_daily_summary"])
        self.check_summary(calls[0], 0)
        self.assertEqual(self.store.alerts(), [])
        self.assertEqual(self.tracking, [])

    def test_matching_observation_enables_conditional_alert(self):
        self.record(CAT, 1)
        calls = self.ask(CONDITIONAL, ["get_daily_summary", "set_alert"])
        self.check_summary(calls[0], 1)
        self.assertEqual(calls[1]["result"], {"species": CAT, "enabled": True})
        self.assertEqual(self.store.alerts(), [CAT])
        self.assertEqual(self.tracking, [])

    def test_tracking_registers_interest_and_updates_application_state(self):
        self.store.save_interest_species(("Chicken",))
        fixture = Path(__file__).resolve().parents[1] / "static" / "demo-scene.jpg"
        devices = DemoDevices(fixture)
        observer = Observer(self.store, devices)
        self.client = create_app(observer, llama_url="http://127.0.0.1:8081").test_client()
        on = self.ask("Domestic Cat을 추적해 줄 수 있나?", ["set_tracking"])[0]
        self.assertEqual(on["result"], {"species": CAT, "enabled": True})
        self.assertTrue(observer.snapshot()["state"]["auto_enabled"])
        self.assertEqual(observer.snapshot()["state"]["interest_species"], ["Chicken", CAT])
        self.assertFalse(devices.led)
        self.assertEqual(self.store.interest_species(), ("Chicken", CAT))

        off = self.ask("Domestic Cat 자동 추적 꺼 줘.", ["set_tracking"])[0]
        self.assertEqual(off["result"], {"species": CAT, "enabled": False})
        self.assertFalse(observer.snapshot()["state"]["auto_enabled"])
        self.assertTrue(devices.led)
        self.assertEqual(self.store.interest_species(), ("Chicken", CAT))
        self.assertEqual(self.store.alerts(), [])

        observer.agent_tracking(CAT, True)
        removed = self.ask("집고양이 추적 멈춰줘 제거좀", ["stop_tracking_and_remove_interest"])[0]
        self.assertEqual(removed["result"], {"species": CAT, "removed": True})
        self.assertFalse(observer.snapshot()["state"]["auto_enabled"])
        self.assertTrue(devices.led)
        self.assertEqual(self.store.interest_species(), ("Chicken",))

    def test_registering_interest_species_calls_only_set_target(self):
        calls = self.ask("Domestic Cat을 조사 대상종으로 등록해 줘", ["set_target"])
        self.assertEqual(calls[0]["result"], {"species": CAT})
        self.assertEqual(self.targets, [CAT])
        self.assertEqual(self.tracking, [])

    def test_registering_multiple_interest_species(self):
        calls = self.ask("Domestic Cat과 Bobcat을 조사 대상종에 추가해 줘", ["add_interest_species"])
        self.assertEqual(calls[0]["result"], {"species": [CAT, "Bobcat"]})
        self.assertEqual(self.targets, [(CAT, "Bobcat")])
        self.assertEqual(self.tracking, [])

    def test_removing_interest_species(self):
        calls = self.ask("조사 대상종에서 Chicken 지워줘", ["remove_interest_species"])
        self.assertEqual(calls[0]["result"], {"species": ["Chicken"], "removed": ["Chicken"]})
        self.assertEqual(self.tracking, [])

    def test_replacing_interest_species_in_one_request(self):
        self.store.save_interest_species(("Bobcat", CAT))
        fixture = Path(__file__).resolve().parents[1] / "static" / "demo-scene.jpg"
        obs = Observer(self.store, DemoDevices(fixture))
        self.client = create_app(obs, llama_url="http://127.0.0.1:8081").test_client()
        call = self.ask("집 고양이 조사 대상종에서 지워주고 닭 조사 대상종에 등록해줘", ["update_interest_species"])[0]
        self.assertEqual(call["result"], {"added": ["Chicken"], "removed": [CAT]})
        self.assertEqual(self.store.interest_species(), ("Bobcat", "Chicken"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
