#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

if [[ "$(uname -m)" != "aarch64" ]]; then
    echo "The Pi installation uses 64-bit Raspberry Pi OS (aarch64)." >&2
    exit 1
fi
sudo apt-get update
sudo apt-get install -y python3-venv python3-picamera2 python3-numpy python3-gpiozero python3-lgpio \
    python3-spidev python3-smbus2 mosquitto curl ca-certificates

/usr/bin/python3 -m venv --system-site-packages .venv
system_numpy="$(/usr/bin/python3 -c 'import numpy; print(numpy.__version__)')"
.venv/bin/python -m pip install "numpy==$system_numpy" -r observer/requirements-video.txt

vendor=observer/static/vendor
mkdir -p "$vendor"
fetch_asset() {
    local url="$1" name="$2"
    curl --fail --location --retry 2 --output "$vendor/$name.part" "$url"
    mv "$vendor/$name.part" "$vendor/$name"
}
fetch_asset 'https://cdn.jsdelivr.net/npm/chart.js@4.4.9/dist/chart.umd.js' chart.umd.js
fetch_asset 'https://cdnjs.cloudflare.com/ajax/libs/paho-mqtt/1.1.0/paho-mqtt.min.js' paho-mqtt.min.js
fetch_asset 'https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/packages/pretendard/dist/web/variable/woff2/PretendardVariable.woff2' PretendardVariable.woff2
fetch_asset 'https://raw.githubusercontent.com/orioncactus/pretendard/v1.3.9/LICENSE' Pretendard-LICENSE.txt

.venv/bin/python -c 'import picamera2, gpiozero, spidev, smbus2, flask, ncnn, ultralytics, lap, paho.mqtt.client'
echo "환경 설치 완료. README에서 카메라·SPI·PWM 설정과 Mosquitto 리스너를 확인하세요."
