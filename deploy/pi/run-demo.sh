#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
repo="$PWD"

broker=wildlife-mqtt-demo.service
qwen=wildlife-qwen-demo.service
observer=wildlife-observer-demo.service
exec 9>"${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/wildlife-demo.lock"
flock -n 9 || { printf '다른 시연 시작·종료 작업이 진행 중입니다.\n' >&2; exit 1; }

case "${1:-start}" in
    start) ;;
    stop)
        for unit in "$observer" "$qwen" "$broker"; do
            if systemctl --user is-active --quiet "$unit"; then
                systemctl --user stop "$unit"
            fi
        done
        exit
        ;;
    *)
        printf '사용법 %s [start|stop]\n' "$0" >&2
        exit 2
        ;;
esac

python="$HOME/.venv/bin/python"
config="$HOME/mos.conf"
calibration="$repo/deploy/pi/calibration.measured.json"
data_dir="${WILDLIFE_DATA_DIR:-$repo/observer-data/pi-demo}"
model="$repo/observer-data/qwen/Qwen3.5-0.8B-Q4_K_M.gguf"
bin="$repo/observer-data/qwen/bin/llama-b12774"

fail() { printf '%s\n' "$*" >&2; exit 1; }
active() { systemctl --user is-active --quiet "$1"; }
listening() { [[ -n "$(ss -H -lnt "sport = :$1")" ]]; }
free_ports() {
    local port
    for port in "$@"; do
        if listening "$port"; then fail "$port 포트가 이미 사용 중입니다."; fi
    done
}

started=()
rollback() {
    local status=$? idx
    if ((status)); then
        for ((idx = ${#started[@]} - 1; idx >= 0; idx--)); do
            systemctl --user stop "${started[idx]}" || true
        done
    fi
}
trap rollback EXIT

start_unit() {
    local unit="$1"
    shift
    systemd-run --user --unit="$unit" --collect --property="WorkingDirectory=$repo" "$@"
    started+=("$unit")
}

wait_for() {
    local label="$1" seconds="$2" deadline
    shift 2
    deadline=$((SECONDS + seconds))
    until "$@" 2>/dev/null; do
        if ((SECONDS >= deadline)); then fail "$label 준비에 실패했습니다. journalctl --user -u $label 로 확인하세요."; fi
        sleep 1
    done
}

broker_ready() { listening 1883 && listening 9001; }
qwen_ready() { curl -fsS -m 2 http://127.0.0.1:8081/health >/dev/null; }
observer_ready() {
    curl -fsS -m 2 http://127.0.0.1:8080/ -o /dev/null &&
        mosquitto_sub -h 127.0.0.1 -t wildlife/state -C 1 -W 2 |
        "$python" -c 'import json,sys; state=json.load(sys.stdin); sys.exit(0 if state["motion_ready"] and state["camera_ok"] else 1)'
}

[[ -x "$python" ]] || fail "$python 가상환경을 먼저 준비해 주세요."
[[ -r "$config" && -r "$calibration" ]] || fail "Mosquitto 설정 또는 팬·틸트 보정 파일을 찾을 수 없습니다."
[[ -r observer/static/vendor/chart.umd.js && -r observer/static/vendor/paho-mqtt.min.js ]] ||
    fail "대시보드 자산이 없습니다. deploy/pi/README.md의 설치 항목을 확인하세요."

if ! active "$observer"; then
    if [[ ! -d /sys/class/pwm/pwmchip0 ]]; then
        printf '부팅 후 PWM을 설정합니다. sudo 비밀번호를 입력하세요.\n'
        sudo dtoverlay pwm-2chan pin=18 func=2 pin2=13 func2=4
    fi
    pinctrl get 13 | grep -q 'PWM0_1' && pinctrl get 18 | grep -q 'PWM0_0' ||
        fail "GPIO13·GPIO18의 PWM 핀 설정을 확인해 주세요."
fi

if ! active "$broker"; then
    free_ports 1883 9001
    start_unit "$broker" "$(command -v mosquitto)" -c "$config"
fi
wait_for "$broker" 12 broker_ready

if ! active "$qwen"; then
    free_ports 8081
    [[ -s "$model" ]] || fail "Qwen GGUF 모델이 없습니다. deploy/pi/README.md의 Qwen 준비 항목을 확인하세요."
    if [[ -x "$bin/llama-server" ]]; then
        export PATH="$bin:$PATH"
        export LD_LIBRARY_PATH="$bin${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    fi
    command -v llama-server >/dev/null || [[ -x observer-data/qwen/llama.cpp/build/bin/llama-server ]] ||
        fail "llama-server가 없습니다. deploy/pi/README.md의 Qwen 준비 항목을 확인하세요."
    start_unit "$qwen" --setenv="PATH=$PATH" --setenv="LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-}" \
        --setenv="LLAMA_ARG_LOAD_MODE=${LLAMA_ARG_LOAD_MODE:-none}" "$repo/deploy/pi/run-qwen.sh"
fi
wait_for "$qwen" 120 qwen_ready

if ! active "$observer"; then
    free_ports 8080
    printf '팬·틸트가 보정 원점으로 이동합니다.\n'
    start_unit "$observer" --property=KillSignal=SIGINT --setenv=OMP_NUM_THREADS=2 \
        --setenv=OPENBLAS_NUM_THREADS=1 --setenv=YOLO_AUTOINSTALL=false \
        "$python" -u -m observer --pi --manual-light-cs --rotate-180 \
        --calibration "$calibration" --data-dir "$data_dir"
fi
wait_for "$observer" 45 observer_ready

read -r address _ <<< "$(hostname -I)"
printf '대시보드 http://%s:8080/\n' "${address:-127.0.0.1}"
printf '준비 완료 · Mosquitto TCP 1883 / WebSocket 9001 · Qwen 8081 · 팬·틸트\n'
