from datetime import timedelta
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

try:
    from observer.web import create_app
except ModuleNotFoundError as error:
    if error.name != "flask":
        raise
    create_app = None

from observer.domain import Detection, utc_now
from observer.runtime import DemoDevices, Observer, jpeg_bytes
from observer.store import LIVE_SENSOR_WINDOW, Store


@unittest.skipIf(create_app is None, "Install observer/requirements.txt to test the Flask app")
class DashboardTest(unittest.TestCase):
    def test_live_preview_keeps_up_while_detector_uses_only_newest_capture(self):
        fixture = Path(__file__).resolve().parents[1] / "static" / "demo-scene.jpg"
        inputs, published, inferred = Queue(), Queue(), Queue()
        release_detector = Event()
        devices = DemoDevices(fixture)

        def detect(frame):
            inferred.put(frame)
            if frame == 1:
                release_detector.wait(timeout=4)
            return devices.scene.copy(), []

        devices.capture_bgr = inputs.get
        devices.detector = Mock(detect=detect)
        with TemporaryDirectory() as folder, patch("observer.runtime.rgb_image", return_value=devices.scene):
            observer = Observer(Store(Path(folder)), devices)
            reader = Thread(target=lambda: self._read_stream(observer.frames, published), daemon=True)
            # Register the real stream reader before sending the first camera input.
            reader.start()
            with observer.frames.ready:
                self.assertTrue(observer.frames.ready.wait_for(lambda: observer.frames.viewers > 0, timeout=1))
            observer.start()
            try:
                inputs.put(1)
                self.assertEqual(inferred.get(timeout=2), 1)
                for frame in (1, 2, 3):
                    if frame > 1:
                        inputs.put(frame)
                    self.assertIn(b"X-Capture-Monotonic:", published.get(timeout=2))
                self.assertTrue(inferred.empty())
                release_detector.set()
                self.assertEqual(inferred.get(timeout=2), 3)
                page = create_app(observer, pi=True).test_client().get("/?view=detections")
                self.assertIn(b'id="camera-feed" src="/video?view=detections"', page.data)
            finally:
                release_detector.set()
                observer.stopping.set()
                inputs.put(None)
                observer.stop()
                reader.join(timeout=2)
            self.assertFalse(reader.is_alive())

    @staticmethod
    def _read_stream(frames, published):
        for packet in frames.stream():
            published.put(packet)

    def test_live_overlay_expires_from_source_capture_and_clears_on_capture_failure(self):
        fixture = Path(__file__).resolve().parents[1] / "static" / "demo-scene.jpg"
        animal = Detection(3, "Domestic Cat", .8, (.2, .2, .6, .6))
        devices = DemoDevices(fixture)
        frames = iter([1, 2, None, 3])
        with TemporaryDirectory() as folder:
            devices.capture_bgr = lambda: next(frames)
            observer = Observer(Store(Path(folder)), devices)
            observer.overlay = (10, [animal], None)
            observer.frames.viewers = 1
            output = []

            def save(jpeg, captured_at):
                output.append(jpeg)
                if captured_at == 13:
                    observer.stopping.set()

            with (patch("observer.runtime.monotonic", side_effect=[10.5, 12, 12.1, 13]),
                  patch("observer.runtime.rgb_image", side_effect=lambda _: devices.scene.copy()),
                  patch.object(observer.frames, "publish", side_effect=save)):
                observer._capture_loop()
            plain = jpeg_bytes(devices.scene)
            self.assertNotEqual(output[0], plain)
            self.assertEqual(output[1:], [plain, plain])
            self.assertIsNone(observer.overlay)

    def test_live_history_and_dashboard_agree_on_latest_40_samples(self):
        with TemporaryDirectory() as folder:
            fixture = Path(__file__).resolve().parents[1] / "static" / "demo-scene.jpg"
            store = Store(Path(folder))
            start = utc_now()
            for elapsed in range(45):
                store.add_sample(start + timedelta(seconds=elapsed * 2), elapsed, 60, 1000)
            observer = Observer(store, DemoDevices(fixture))
            with create_app(observer).test_client() as client:
                self.assertIn(f'data-live-sensor-window="{LIVE_SENSOR_WINDOW}"'.encode(), client.get("/").data)
                items = client.get("/api/sensors/history?period=live").get_json()["items"]
                self.assertEqual([item["temperature_c"] for item in items], list(range(5, 45)))

    def test_dashboard_http_simulation(self):
        with TemporaryDirectory() as folder:
            fixture = Path(__file__).resolve().parents[1] / "static" / "demo-scene.jpg"
            observer = Observer(Store(Path(folder)), DemoDevices(fixture), frame_period=0.025)
            animal = Detection(1, "Domestic Cat", 0.91, (0.20, 0.25, 0.70, 0.75))
            image = observer.devices.scene
            observer.devices.frame = lambda state: (image.copy(), [animal])
            expected = image.copy()
            observer._draw_detections(expected, [animal], None)
            observer.start()
            try:
                client = create_app(observer).test_client()
                page = client.get("/")
                self.assertEqual(page.status_code, 200)
                self.assertIn(b"/video", page.data)
                self.assertEqual(page.data.decode().count('<option value="Domestic Cat">집고양이 (Domestic Cat)</option>'), 1)
                self.assertNotIn(b'id="species"', page.data)
                self.assertIn(b'id="target-species"', page.data)
                self.assertIn(b'id="agent-conversation"', page.data)
                self.assertIn("조사 대상종 추가·제거, 자동 추적, 관측 기록 조회를 요청할 수 있어요.", page.get_data(as_text=True))
                self.assertIn(b'src="/video"', client.get("/?view=detections").data)
                self.assertFalse(observer.control.enabled)
                with client.get("/video?view=detections", buffered=False) as annotated:
                    self.assertIn(b"image/jpeg", next(iter(annotated.response)))
                self.assertFalse(observer.control.enabled)
                with client.get("/static/dashboard.js") as script:
                    self.assertEqual(script.status_code, 200)
                video = client.get("/video", buffered=False)
                try:
                    packet = next(iter(video.response))
                    self.assertTrue(packet.startswith(b"--frame\r\nContent-Type: image/jpeg"))
                    _, jpeg = packet.split(b"\r\n\r\n", 1)
                    self.assertEqual(jpeg.removesuffix(b"\r\n"), jpeg_bytes(expected))
                    self.assertFalse(observer.control.enabled)
                finally:
                    video.close()
                registration = client.post("/api/agent", json={"message": "Domestic Cat을 조사 대상종으로 등록해 줘"})
                self.assertEqual(registration.status_code, 200)
                self.assertEqual(registration.get_json()["calls"][0]["name"], "set_target")
                state = client.get("/api/demo/state").get_json()["state"]
                self.assertEqual(state["target_species"], "Domestic Cat")
                self.assertFalse(state["auto_enabled"])
                more = client.post("/api/agent", json={"message": "Domestic Cat과 Bobcat을 조사 대상종에 추가해 줘"})
                self.assertEqual(more.get_json()["calls"][0]["result"], {"species": ["Domestic Cat", "Bobcat"]})
                state = client.get("/api/demo/state").get_json()["state"]
                self.assertEqual(state["interest_species"], ["Domestic Cat", "Bobcat"])
                self.assertFalse(state["auto_enabled"])
                reopened = Store(observer.store.directory)
                self.assertEqual(reopened.interest_species(), ("Domestic Cat", "Bobcat"))
                removed = client.post("/api/agent", json={"message": "조사 대상종에서 Bobcat 지워줘"})
                self.assertEqual(removed.get_json()["calls"][0]["result"]["removed"], ["Bobcat"])
                self.assertEqual(reopened.interest_species(), ("Domestic Cat",))
                again = client.post("/api/agent", json={"message": "Bobcat을 조사 대상종에서 빼 줘"})
                self.assertEqual(again.get_json()["calls"][0]["result"]["removed"], [])
                self.assertIn("등록된 조사 대상종이 아니에요", again.get_json()["answer"])
                body = {"request_id": "smoke", "action": "set_auto", "enabled": True}
                state = client.post("/api/demo/command", json=body).get_json()
                self.assertTrue(state["auto_enabled"])
                self.assertEqual(state["applied_request_id"], "smoke")
                response = client.post("/api/agent", json={"message": "오늘 Domestic Cat이 몇 번 나왔어?"})
                self.assertEqual(response.status_code, 200)
                call = response.get_json()["calls"][0]
                self.assertEqual(call["name"], "get_daily_summary")
                self.assertGreater(call["result"]["count"], 0)
                self.assertIn("마지막 관측", response.get_json()["answer"])
                row = client.get("/api/observations").get_json()["items"][0]
                photo = client.get(row["image_url"])
                self.assertEqual(photo.mimetype, "image/jpeg")
                photo.close()
                self.assertEqual(len(client.get("/api/sensors/history?period=week").get_json()["items"]), 12)
                self.assertEqual(client.get("/api/sensors/history?period=hour").status_code, 400)
            finally:
                observer.stop()

    def test_mqtt_mode_hides_demo_command_endpoint(self):
        with TemporaryDirectory() as folder:
            fixture = Path(__file__).resolve().parents[1] / "static" / "demo-scene.jpg"
            observer = Observer(Store(Path(folder)), DemoDevices(fixture))
            with create_app(observer, mqtt_ws_port=9001).test_client() as client:
                self.assertIn(b'data-mqtt-port="9001"', client.get("/").data)
                self.assertEqual(client.post("/api/demo/command", json={}).status_code, 404)
