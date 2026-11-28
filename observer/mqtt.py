import json
import logging


LOG = logging.getLogger(__name__)
QOS = {"state": (1, True), "telemetry": (0, False), "appearance": (1, False)}


class MqttBridge:
    def __init__(self, observer, host, port):
        from paho.mqtt.client import CallbackAPIVersion, Client

        self.observer = observer
        self.client = Client(CallbackAPIVersion.VERSION2)
        self.client.on_connect = self._connected
        self.client.on_message = self._message
        self.host, self.port = host, port

    def start(self):
        self.observer.publish = self.publish
        self.client.connect_async(self.host, self.port, keepalive=30)
        self.client.loop_start()

    def stop(self):
        self.observer.publish = lambda topic, payload: None
        self.client.disconnect()
        self.client.loop_stop()

    def publish(self, topic, payload):
        if self.client.is_connected():
            qos, retain = QOS[topic]
            self.client.publish(f"wildlife/{topic}", json.dumps(payload), qos=qos, retain=retain)

    def _connected(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            LOG.warning("MQTT broker rejected connection: %s", reason_code)
            return
        client.subscribe("wildlife/cmd", qos=1)
        self.publish("state", self.observer.control.state())

    def _message(self, client, userdata, message):
        if message.retain or len(message.payload) > 4096:
            return
        try:
            self.observer.command(json.loads(message.payload))
        except (ValueError, UnicodeError, RuntimeError) as error:
            LOG.warning("MQTT command rejected: %s", error)
