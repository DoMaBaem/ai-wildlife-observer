import argparse
import logging
from pathlib import Path

from .mqtt import MqttBridge
from .runtime import DemoDevices, Observer
from .store import Store
from .web import create_app


def main():
    parser = argparse.ArgumentParser(description="Wildlife observation dashboard in local development mode")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--data-dir", type=Path, default=Path("observer-data"))
    parser.add_argument("--mqtt", action="store_true")
    parser.add_argument("--mqtt-host", default="127.0.0.1")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--mqtt-ws-port", type=int, default=9001)
    parser.add_argument("--llama-url", help="Base URL of a local llama.cpp server")
    parser.add_argument("--video-file", type=Path, help="Run the real NCNN detector and ByteTrack on a video file")
    parser.add_argument("--model", type=Path, default=Path("models/best_ncnn_model"))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    fixture = Path(__file__).parent / "static" / "demo-scene.jpg"
    if args.video_file:
        from .video_file import VideoFileDevices
        devices = VideoFileDevices(fixture, args.video_file, args.model)
    else:
        devices = DemoDevices(fixture)
    observer = Observer(Store(args.data_dir), devices)
    app = create_app(observer, mqtt_ws_port=args.mqtt_ws_port if args.mqtt else None,
                     llama_url=args.llama_url, camera_label="동영상 파일" if args.video_file else "모의 입력")
    bridge = MqttBridge(observer, args.mqtt_host, args.mqtt_port) if args.mqtt else None
    try:
        if bridge:
            bridge.start()
        observer.start()
        app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    finally:
        observer.stop()
        if bridge:
            bridge.stop()
        if args.video_file:
            devices.close()


if __name__ == "__main__":
    main()
