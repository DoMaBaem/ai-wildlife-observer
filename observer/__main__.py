import argparse
from contextlib import ExitStack
import logging
from pathlib import Path

from .mqtt import MqttBridge
from .runtime import DemoDevices, Observer
from .store import Store
from .vision import DEFAULT_MODEL_DIR
from .web import create_app


def main():
    parser = argparse.ArgumentParser(description="Wildlife observer for Raspberry Pi or local development")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--pi", action="store_true", help="Use the physical Raspberry Pi devices")
    inputs.add_argument("--demo", action="store_true", help="Use simulated devices for local development")
    inputs.add_argument("--video-file", type=Path, help="Run the real detector and tracker on a video file")
    parser.add_argument("--host", help="HTTP bind address (Pi: all interfaces; demo: loopback)")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--data-dir", type=Path, help="Override the storage directory for this mode")
    parser.add_argument("--mqtt", action="store_true")
    parser.add_argument("--mqtt-host", default="127.0.0.1")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--mqtt-ws-port", type=int, default=9001)
    parser.add_argument("--llama-url", help="Base URL of a local llama.cpp server")
    parser.add_argument("--calibration", type=Path, help="Measured Pi servo geometry and tracking parameters")
    parser.add_argument("--pwm-chip", help="Override the BCM2711 PWM controller's sysfs directory")
    parser.add_argument("--rotate-180", action="store_true", help="Rotate the physical camera input by 180 degrees")
    parser.add_argument("--manual-light-cs", action="store_true",
                        help="Select the MCP3202 with BCM12 when SPI0 CS0 is still on BCM8")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL_DIR)
    args = parser.parse_args()
    pi = not args.demo and args.video_file is None
    data_dir = args.data_dir or Path("observer-data")
    if args.data_dir is None and not pi:
        data_dir /= "demo" if args.demo else "video"

    if (args.calibration or args.pwm_chip) and not pi:
        parser.error("--calibration and --pwm-chip require --pi")
    if args.manual_light_cs and not pi:
        parser.error("--manual-light-cs requires --pi")
    logging.basicConfig(level=logging.INFO)
    fixture = Path(__file__).parent / "static" / "demo-scene.jpg"
    with ExitStack() as resources:
        config = None
        if pi:
            from .pi_devices import PiDevices
            from .pwm import load_calibration

            axes, config = load_calibration(args.calibration) if args.calibration else (None, None)
            devices = PiDevices(args.model, axes, args.pwm_chip, manual_light_cs=args.manual_light_cs,
                                rotate_180=args.rotate_180)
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
        observer = Observer(Store(data_dir), devices, config=config,
                            frame_period=0.01 if pi else 0.15)
        if pi:
            observer.independent_preview = devices.start_preview_stream(observer.publish_preview)
            devices.button.when_pressed = observer.button_pressed
        use_mqtt = pi or args.mqtt
        app = create_app(observer, mqtt_ws_port=args.mqtt_ws_port if use_mqtt else None, pi=pi,
                         llama_url=args.llama_url or ("http://127.0.0.1:8081" if pi else None),
                         camera_label=label)
        if use_mqtt:
            bridge = MqttBridge(observer, args.mqtt_host, args.mqtt_port)
            bridge.start()
            resources.callback(bridge.stop)
        resources.callback(observer.stop)
        observer.start()
        app.run(host=args.host or ("0.0.0.0" if pi else "127.0.0.1"), port=args.port,
                threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
