from pathlib import Path
import json
import os
from queue import Empty, Queue
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from observer.mqtt import MqttBridge
from observer.runtime import Observer, DemoDevices
from observer.store import Store


@unittest.skipUnless(shutil.which("mosquitto"), "requires a Mosquitto broker with WebSocket support")
class BrokerTest(unittest.TestCase):
    def test_websocket_command_reaches_tcp_subscriber_and_is_acknowledged_once(self):
        import paho.mqtt.client as mqtt

        with socket.socket() as tcp_socket, socket.socket() as ws_socket:
            tcp_socket.bind(("127.0.0.1", 0))
            ws_socket.bind(("127.0.0.1", 0))
            tcp_port, ws_port = tcp_socket.getsockname()[1], ws_socket.getsockname()[1]
        with (TemporaryDirectory() as temp,
              TemporaryDirectory(dir=os.environ.get("MOSQUITTO_TEST_CONFIG_DIR")) as config_dir):
            path = Path(temp)
            config = Path(config_dir) / "mosquitto.conf"
            config.write_text(f"listener {tcp_port} 127.0.0.1\nprotocol mqtt\n"
                              f"listener {ws_port} 127.0.0.1\nprotocol websockets\nallow_anonymous true\n")
            process = subprocess.Popen(["mosquitto", "-c", str(config)])
            try:
                deadline = monotonic() + 8
                while True:
                    try:
                        with socket.create_connection(("127.0.0.1", tcp_port), timeout=0.3):
                            break
                    except OSError:
                        if process.poll() is not None or monotonic() >= deadline:
                            self.fail("Mosquitto could not open the test listeners")
                        sleep(0.05)
                observer = Observer(Store(path / "data"), DemoDevices(Path(__file__).resolve().parents[1]
                                                                      / "static" / "demo-scene.jpg"))
                bridge = MqttBridge(observer, "127.0.0.1", tcp_port)
                web = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, transport="websockets")
                messages = Queue()
                web.on_message = lambda client, userdata, msg: messages.put(json.loads(msg.payload))
                web.on_connect = lambda client, userdata, flags, reason, properties: client.subscribe(
                    "wildlife/state", qos=1
                )
                bridge.start()
                try:
                    web.connect("127.0.0.1", ws_port)
                    web.loop_start()
                    initial = messages.get(timeout=10)
                    self.assertFalse(initial["auto_enabled"])
                    cmd = {"request_id": "physical-roundtrip", "action": "move_camera", "direction": "right"}
                    for _ in range(2):
                        web.publish("wildlife/cmd", json.dumps(cmd), qos=1)
                        ack = messages.get(timeout=8)
                        self.assertEqual(ack["applied_request_id"], cmd["request_id"])
                        self.assertEqual(ack["pan_deg"], initial["pan_deg"] + 6)
                except Empty:
                    self.fail("Timed out waiting for MQTT state")
                finally:
                    web.disconnect()
                    web.loop_stop()
                    bridge.stop()
            finally:
                process.terminate()
                process.wait(timeout=5)
