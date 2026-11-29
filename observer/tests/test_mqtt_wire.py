import json
import os
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
import unittest

from observer.mqtt import MqttBridge
from observer.runtime import DemoDevices, Observer
from observer.store import Store


@unittest.skipUnless(os.environ.get("OBSERVER_TEST_MQTT") == "1", "requires a dedicated test broker")
class BrokerTest(unittest.TestCase):
    def test_websocket_command_reaches_tcp_subscriber_and_is_acknowledged_once(self):
        import paho.mqtt.client as mqtt

        with TemporaryDirectory() as temp:
            fixture = Path(__file__).resolve().parents[1] / "static" / "demo-scene.jpg"
            observer = Observer(Store(Path(temp)), DemoDevices(fixture))
            bridge = MqttBridge(observer, "127.0.0.1", 1883)
            browser = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, transport="websockets")
            messages = Queue()
            browser.on_message = lambda client, userdata, msg: messages.put(json.loads(msg.payload))
            browser.on_connect = lambda client, userdata, flags, reason, properties: client.subscribe(
                "wildlife/state", qos=1
            )
            bridge.start()
            try:
                browser.connect("127.0.0.1", 9001)
                browser.loop_start()
                self.assertFalse(messages.get(timeout=10)["auto_enabled"])
                command = {"request_id": "test-wire", "action": "move_camera", "direction": "right"}
                for _ in range(2):
                    browser.publish("wildlife/cmd", json.dumps(command), qos=1).wait_for_publish(4)
                    state = messages.get(timeout=6)
                    self.assertEqual(state["applied_request_id"], command["request_id"])
                    self.assertEqual(state["pan_deg"], 96)
            finally:
                browser.disconnect()
                browser.loop_stop()
                bridge.stop()
