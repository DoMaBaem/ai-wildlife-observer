"""Check a running observer and llama-server on the physical Raspberry Pi."""

import argparse
import json
import math
import socket
import sys
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from queue import Empty, Queue
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def require(condition, description):
    if not condition:
        raise ValueError(description)


def get_json(url, *, message=None, timeout=10):
    data = json.dumps({"message": message}).encode() if message is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def camera_frames(base, timeout):
    from PIL import Image

    with urlopen(base + "/video", timeout=timeout) as stream:
        header = stream.headers
        require(header.get_content_type() == "multipart/x-mixed-replace", "Expected an MJPEG stream")
        boundary = header.get_param("boundary")
        require(boundary, "MJPEG response has no frame boundary")
        delimiter = b"--" + boundary.encode("ascii") + b"\r\n"
        pending = bytearray()
        frames = 0
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            chunk = stream.read1(32 * 1024)
            require(chunk, "Camera stream ended")
            pending.extend(chunk)
            require(len(pending) <= 8 * 1024 * 1024, "Invalid or oversized MJPEG frame")
            while (stop := pending.find(delimiter, len(delimiter))) >= 0:
                require(pending.startswith(delimiter), "Invalid MJPEG boundary")
                part = bytes(pending[len(delimiter):stop])
                del pending[:stop]
                headers, separator, jpeg = part.partition(b"\r\n\r\n")
                require(separator and b"image/jpeg" in headers.lower(), "Expected a JPEG frame")
                with Image.open(BytesIO(jpeg)) as image:
                    require(image.format == "JPEG", "Invalid camera JPEG")
                    image.load()
                    frames += 1
                    if frames == 2:
                        return {"decoded_frames": frames, "size": list(image.size)}
    raise TimeoutError("No two complete camera frames arrived before the timeout")


def live_sensors(port, timeout):
    from paho.mqtt.client import CallbackAPIVersion, Client

    received = Queue()
    topic = "wildlife/telemetry"
    client = Client(CallbackAPIVersion.VERSION2, transport="websockets")

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            received.put(ValueError(f"Broker rejected connection: {reason_code}"))
        else:
            client.subscribe(topic, qos=0)

    def on_message(client, userdata, message):
        if message.topic == topic and not message.retain:
            received.put(message.payload)

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect_async("127.0.0.1", port)
    client.loop_start()
    deadline = monotonic() + timeout
    last_error = ""
    try:
        while (remaining := deadline - monotonic()) > 0:
            try:
                payload = received.get(timeout=remaining)
            except Empty:
                break
            if isinstance(payload, Exception):
                raise payload
            sample = json.loads(payload)
            missing = [key for key in ("temperature_c", "humidity_pct", "light_adc")
                       if type(sample.get(key)) not in (int, float) or not math.isfinite(sample[key])]
            if missing:
                last_error = "Missing sensor values: " + ", ".join(missing)
                continue
            require(0 <= sample["humidity_pct"] <= 100 and 0 <= sample["light_adc"] <= 4095,
                    "Humidity or light is outside the sensor range")
            return sample
        raise TimeoutError(last_error or f"No live {topic} message on WebSocket port {port}")
    finally:
        client.disconnect()
        client.loop_stop()


def run(args, report):
    model_file = Path("/proc/device-tree/model")
    require(model_file.is_file(), "Run this command on the physical Raspberry Pi 4")
    board = model_file.read_text().rstrip("\x00\n")
    require("Raspberry Pi 4" in board, f"Unexpected board: {board}")
    report["board"] = board
    subdevices = [path.read_text().strip() for path in Path("/sys/class/video4linux").glob("v4l-subdev*/name")]
    sensor = next((name for name in subdevices if "ov5647" in name.lower()), None)
    require(sensor, f"No OV5647 video subdevice found: {subdevices}")
    report["camera_sensor"] = sensor
    base = f"http://127.0.0.1:{args.http_port}"
    with urlopen(base + "/", timeout=10) as response:
        dashboard = response.read().decode("utf-8")
    require('data-device="라즈베리파이"' in dashboard and "OV5647" in dashboard,
            "Start the physical observer with --pi")
    report["camera"] = camera_frames(base, args.device_timeout)
    report["telemetry"] = live_sensors(args.ws_port, args.device_timeout)
    history = get_json(base + "/api/sensors/history?period=live")
    require(report["telemetry"] in history["items"], "MQTT sample missing from saved sensor history")

    if args.before_qwen:
        # A loaded or loading model would contaminate the no-Qwen baseline.
        try:
            probe = socket.create_connection(("127.0.0.1", args.llama_port), timeout=2)
        except ConnectionRefusedError:
            pass
        else:
            probe.close()
            raise ValueError("The llama.cpp port is already listening")
        report["performance_before_qwen"] = get_json(base + "/api/performance")
        require((report["performance_before_qwen"]["tracking_fps"] or 0) > 0, "No current camera FPS")
        return

    props = get_json(f"http://127.0.0.1:{args.llama_port}/props")
    model = Path(props.get("model_path") or "").name
    require(model == "Qwen3.5-0.8B-Q4_K_M.gguf", f"Unexpected llama.cpp model: {model!r}")
    report["gguf"] = model
    report["performance_loaded"] = get_json(base + "/api/performance")

    # A completed Korean calendar day keeps the reference count stable during inference.
    kst = timezone(timedelta(hours=9))
    date = (datetime.now(kst).date() - timedelta(days=1)).isoformat()
    species = "Domestic Cat"
    query = urlencode({"date": date, "species": species})
    expected = len(get_json(base + "/api/observations?" + query)["items"])
    prompt = f"{date} {species} 출현 횟수를 조회해 줘."
    samples = report["performance_during_request"] = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        response = pool.submit(get_json, base + "/api/agent", message=prompt, timeout=args.agent_timeout)
        while not response.done():
            samples.append(get_json(base + "/api/performance"))
            wait([response], timeout=5)
        result = response.result()
    require(result.get("provider") == "qwen", "The request did not use Qwen")
    calls = result.get("calls") or []
    require(len(calls) == 1 and calls[0].get("name") == "get_daily_summary",
            f"Unexpected tool calls: {[c.get('name') for c in calls]}")
    summary = calls[0]["result"]
    require((summary.get("species"), summary.get("date"), summary.get("count")) == (species, date, expected),
            f"Summary does not match the observation API for {species} on {date}")
    report["agent"] = {"tool": "get_daily_summary", "date": date, "species": species,
                       "count": expected, "elapsed_ms": result["elapsed_ms"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--http-port", type=int, default=8080)
    parser.add_argument("--ws-port", type=int, default=9001)
    parser.add_argument("--llama-port", type=int, default=8081)
    parser.add_argument("--before-qwen", action="store_true", help="Check devices and save the unloaded baseline")
    parser.add_argument("--device-timeout", type=int, default=45, metavar="SECONDS")
    parser.add_argument("--agent-timeout", type=int, default=360, metavar="SECONDS")
    args = parser.parse_args()
    if min(args.device_timeout, args.agent_timeout) <= 0:
        parser.error("timeouts must be positive")
    report = {}
    try:
        run(args, report)
    except (OSError, ValueError, KeyError, TypeError, ImportError) as error:
        if isinstance(error, HTTPError):
            detail = error.read(2048).decode(errors="replace")
            report["error"] = f"{error}: {detail}"
        else:
            report["error"] = str(error)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int("error" in report)


if __name__ == "__main__":
    sys.exit(main())
