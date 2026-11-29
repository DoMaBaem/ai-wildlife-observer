import argparse
from contextlib import ExitStack
import logging
from pathlib import Path

from .mqtt import MqttBridge
from .runtime import DemoDevices, Observer
from .store import Store
from .web import create_app


def main():
    parser = argparse.ArgumentParser(description="Wildlife observer for Raspberry Pi or local development")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--pi", action="store_true", help="Use the physical Raspberry Pi devices")
    inputs.add_argument("--video-file", type=Path, help="Run the real detector and tracker on a video file")
    parser.add_argument("--host", help="HTTP bind address (Pi: all interfaces; demo: loopback)")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--data-dir", type=Path, default=Path("observer-data"))
    parser.add_argument("--mqtt", action="store_true")
    parser.add_argument("--mqtt-host", default="127.0.0.1")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--mqtt-ws-port", type=int, default=9001)
    parser.add_argument("--llama-url", help="Base URL of a local llama.cpp server")
    parser.add_argument("--calibration", type=Path, help="Measured Pi servo geometry and tracking parameters")
    parser.add_argument("--pwm-chip", help="Override the BCM2711 PWM controller's sysfs directory")
    parser.add_argument("--model", type=Path, default=Path("models/best_ncnn_model"))
    args = parser.parse_args()

    if (args.calibration or args.pwm_chip) and not args.pi:
        parser.error("--calibration and --pwm-chip require --pi")
    logging.basicConfig(level=logging.INFO)
    fixture = Path(__file__).parent / "static" / "demo-scene.jpg"
    with ExitStack() as resources:
        config = None
        if args.pi:
            from .pi_devices import PiDevices
            from .pwm import load_calibration

            axes, config = load_calibration(args.calibration) if args.calibration else (None, None)
            devices = PiDevices(args.model, axes, args.pwm_chip)
            resources.callback(devices.close)
            label = "OV5647"
        elif args.video_file:
            from .video_file import VideoFileDevices
            devices = VideoFileDevices(fixture, args.video_file, args.model)
            resources.callback(devices.close)
            label = "동영상 파일"
        else:
            devices = DemoDevices(fixture)
            label = "모의 입력"
        observer = Observer(Store(args.data_dir), devices, config=config,
                            frame_period=0.01 if args.pi else 0.15)
        if args.pi:
            devices.button.when_pressed = observer.button_pressed
        use_mqtt = args.pi or args.mqtt
        app = create_app(observer, mqtt_ws_port=args.mqtt_ws_port if use_mqtt else None, pi=args.pi,
                         llama_url=args.llama_url or ("http://127.0.0.1:8081" if args.pi else None),
                         camera_label=label)
        if use_mqtt:
            bridge = MqttBridge(observer, args.mqtt_host, args.mqtt_port)
            bridge.start()
            resources.callback(bridge.stop)
        resources.callback(observer.stop)
        observer.start()
        app.run(host=args.host or ("0.0.0.0" if args.pi else "127.0.0.1"), port=args.port,
                threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
