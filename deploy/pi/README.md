# Raspberry Pi 4에서 실행

대상은 64비트 Raspberry Pi OS, OV5647 카메라, HTU21D, MCP3202와 GPIO 직결 팬·틸트 서보다. 아래 명령은 저장소 루트에서 실행한다.

## 1. 최초 설치

```bash
git clone https://github.com/DoMaBaem/ai-wildlife-observer.git
cd ai-wildlife-observer
bash deploy/pi/setup.sh
```

설치 스크립트는 시스템 Python과 호환되는 Picamera2, GPIO 및 통신 패키지를 apt로 설치하고, 시스템 패키지를 볼 수 있는 가상환경에 모델 실행 패키지를 설치한다. Chart.js, Paho JavaScript, 한글 웹 글꼴 Pretendard도 이때 받아 파이가 대시보드에 직접 제공한다. 첫 센서값을 기다리는 동안 표시하는 Skullet은 저장소에 포함되어 있다.

## 2. 카메라와 통신 핀

부트 설정 `/boot/firmware/config.txt`의 해당 Pi에 적용되는 구역에 아래 구성을 맞추고 변경한 경우 재부팅한다. 구형 설치는 `/boot/config.txt`를 사용한다. 이미 설정한 항목은 중복 추가하지 않는다.

```ini
camera_auto_detect=1
dtparam=i2c_arm=on
dtparam=spi=on
dtoverlay=spi0-1cs,cs0_pin=12
dtparam=audio=off
dtoverlay=pwm-2chan,pin=18,func=2,pin2=13,func2=4
```

| 기능 | 실제 연결 |
| --- | --- |
| 온습도 | HTU21D 주소 0x40, I²C 1, SDA BCM2, SCL BCM3 |
| 조도 | MCP3202 CH0, SPI0 MISO BCM9, MOSI BCM10, SCLK BCM11, CS BCM12 |
| 상태와 토글 | BCM6 LED, BCM21 버튼(3.3 V에 연결, 내부 풀다운) |
| 서보 신호 | 좌우 BCM13 PWM1, 상하 BCM18 PWM0, 50 Hz |

`rpicam-hello --list-cameras`에서 OV5647을 확인한다. 호환 카메라가 자동으로 잡히지 않으면 자동 감지를 끄고 해당 CSI 포트에 `dtoverlay=ov5647`를 지정한다. 실행 계정에 카메라·GPIO·I²C·SPI 장치 권한이 필요하다. 서보 보정 시에는 PWM의 export와 채널 속성에도 쓰기 권한이 필요하다. 제공된 Pi OS의 udev 규칙과 `groups`, `ls -l /sys/class/pwm/pwmchip*/export`로 확인한다.

## 3. 브로커와 앱 시작

설치와 보정이 끝난 시연 파이에서는 저장소 루트에서 `./deploy/pi/run-demo.sh` 한 줄로 시작한다. 홈의 `~/mos.conf`를 사용하는 Mosquitto, 로컬 Qwen, 실측 보정 파일을 적용한 Flask 앱이 순서대로 준비되고 마지막에 접속 주소가 출력된다. 앱이 새로 시작될 때 팬·틸트가 보정 원점으로 이동한다. 재부팅 뒤 PWM 핀 설정이 빠져 있으면 같은 명령에서 sudo 비밀번호를 요청한다. 실행 중인 시연 서비스는 다시 사용한다.

시연을 마치면 `./deploy/pi/run-demo.sh stop`을 실행한다. 기본 관측 데이터는 `observer-data/pi-demo`를 사용한다. 별도 시연 데이터를 사용하려면 시작 명령에 `WILDLIFE_DATA_DIR=/경로`를 지정한다. 실행 로그는 `journalctl --user -u wildlife-observer-demo.service`에서 확인한다.

### 개별 실행과 진단

이 시연 파이에서는 홈 디렉터리의 Mosquitto 설정을 사용한다. 브로커가 이미 두 포트에서 실행 중이면 그대로 둔다. 꺼져 있을 때는 첫 번째 터미널에서 다음 명령을 실행한다.

```bash
mosquitto -c "$HOME/mos.conf"
```

파이 앱은 TCP 1883, 노트북 브라우저는 WebSocket 9001에 접속한다. 카메라가 거꾸로 장착된 본체에는 `--rotate-180`을 사용한다. 기본 화면은 최신 카메라 영상에 최근 YOLO 검출 박스와 종·ID·신뢰도를 겹쳐 보여준다. 동물이 빠르게 움직이면 박스가 실제 위치보다 늦게 따라올 수 있다. 카메라 위에서 ‘YOLO가 분석한 프레임’을 선택하거나 `/?view=detections`를 열면 박스와 원본 프레임이 정확히 대응한다. 두 화면 모두 같은 YOLO·ByteTrack 결과를 사용한다. 자동 추적 OFF에서는 서보 추종과 새 출현 표시를 멈추고 관측은 계속 기록한다. ON에서 조사 대상종의 출현 표시를 켜 두면 새 관측 행이 생길 때 대시보드의 ‘추적 제어’ 아래에 종과 출현 시각이 한 줄로 표시된다. 에이전트에 “Domestic Cat 출현 표시를 켜 줘” 또는 “Domestic Cat 출현 표시를 꺼 줘”라고 요청할 수 있다.

노트북에서 `http://<파이-IP>:8080`을 연다. 기본 실행 명령 `.venv/bin/python -m observer`도 위 실기 모드를 선택한다. Picamera2의 실제 프레임을 NCNN·ByteTrack으로 처리하고 HTU21D와 MCP3202 측정값을 SQLite에 저장한다. 서보 보정 전에는 영상, 검출 기록, 센서, 웹 통신을 확인할 수 있다. 자동 추적 OFF에서도 검출 영상을 표시하며, 검출된 개체는 관측 기록 표에 나타난다. 이때 LED는 켜지고 서보 출력은 비활성이다.

## 4. 팬·틸트 보정과 추적

현재 부팅한 Pi 4에서 `/proc/device-tree/soc/spi@7e204000/cs-gpios`의 CS0 핀이 BCM8이고 MCP3202의 CS 선이 BCM12라면, `--pi --manual-light-cs`로 시작한다. 이 옵션은 SPI0의 자동 CS를 끄고 한 번 전송하는 동안 GPIO12를 LOW로 유지한다. CS0를 BCM12에 매핑한 부트 설정에서는 기존 `--pi` 명령을 사용한다. 카메라·센서 단계에는 보정 파일을 지정하지 않는다.

### 실측 보정 파일로 시연

[실측 보정 파일](calibration.measured.json)은 이번 시연에서 사용한 장착 상태의 값이다. 시작하면 팬(GPIO13)은 1725 µs, 틸트(GPIO18)는 2375 µs의 기준 자세로 이동한다. 기구·케이블 여유를 확인한 상태에서 시작한다. 장착 위치와 기구가 바뀌면 해당 장치에서 범위를 다시 측정한다.

```bash
cd ~/final/ai-wildlife-observer
source "$HOME/.venv/bin/activate"
OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1 YOLO_AUTOINSTALL=false \
python -u -m observer --pi --manual-light-cs --rotate-180 \
  --calibration deploy/pi/calibration.measured.json --data-dir observer-data/demo-final
```

노트북에서 `http://<파이-IP>:8080/`을 열고, 관측 기록은 `observer-data/demo-final/observations.sqlite3`에서 확인한다. 이미 실행 중인 Qwen은 `127.0.0.1:8081`에서 연결된다. 이 파이에서 내려받은 실행용 바이너리로 Qwen을 다시 띄울 때는 저장소 루트에서 다음을 실행한다.

```bash
QWEN_BIN="$PWD/observer-data/qwen/bin/llama-b12774"
PATH="$QWEN_BIN:$PATH" LD_LIBRARY_PATH="$QWEN_BIN${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
QWEN_CONTEXT=1024 QWEN_THREADS=2 bash deploy/pi/run-qwen.sh
```

### 새 시연 폴더와 실제 증거

아래 명령은 저장소 루트에서 실행한다. `RUN`은 모든 터미널에서 같은 절대 경로로 지정한다. 한 날짜의 첫 출현 전후 비교가 끝날 때까지 같은 데이터 폴더를 유지한다.

```bash
# 터미널 A. 실행 시각이 다른 새 폴더에서 1회 시작 (BCM12 수동 CS 구성)
RUN=$(mktemp -d "$HOME/field-demo-XXXXXXXX")
mkdir "$RUN/checks"
echo "$RUN"
.venv/bin/python -u -m observer --pi --manual-light-cs --rotate-180 --data-dir "$RUN/data" 2>&1 | tee -a "$RUN/checks/app.log"
```

1. 노트북에서 파이의 LAN 주소와 8080번 포트로 접속한다. 사진을 카메라 밖에 두고 실시간 영상, EMA, 일·주·월 및 날짜·종 필터를 확인한다. 실시간 센서 그래프는 최근 40개 측정값을 표시하며, EMA는 새 측정값에 0.15, 직전 EMA에 0.85의 가중치를 적용한다. 터미널 B에서 `.venv/bin/python deploy/pi/check_runtime.py --before-qwen > "$RUN/checks/baseline.json"`을 실행하고 성공을 확인한다.
2. 터미널 C에서 위 Qwen 실행 명령으로 컨텍스트 1024와 CPU 2스레드를 사용한다. 8081의 `/health`가 준비되면 터미널 B에서 `.venv/bin/python deploy/pi/check_runtime.py > "$RUN/checks/runtime.json"`으로 로드 후·요청 중 성능을 기록한다.
3. 노트북 녹화를 시작한다. 첫 고양이 전 `.venv/bin/python deploy/pi/check_alert.py before --data-dir "$RUN/data" | tee "$RUN/checks/before.json"`으로 실제 조건부 요청과 SQLite의 0건·출현 표시 OFF를 함께 보인다.
4. 앱을 Ctrl+C로 종료한다. 장착 상태에서 팬·틸트를 한 축씩 보정한다. 아래 보정 명령에 각각 `--step-us 5 --output "$RUN/calibration.json"`을 추가할 수 있다. 시작값은 이미 시험한 자세를 확인해 선택한다. min/max는 명령을 제한하는 경계이며 실측 한계는 직접 표시한다. 눈금 또는 각도계로 각도를 읽고 양쪽 한계에서 각각 `r`로 실제 원점 복귀를 확인한다.
5. 두 축이 원점으로 움직인다는 것을 관찰자에게 먼저 알리고 준비 응답을 받는다. 같은 실행 명령과 같은 데이터 폴더에 `--calibration "$RUN/calibration.json"`을 추가해 재시작한다. 자동 추적은 OFF로 시작한다.
6. 장면 ①·② 순서로 촬영하고 사진을 치워 마지막 관측 시각이 멎으면 `check_alert.py after`와 `check_alert.py summary`를 각각 3번과 같은 방식으로 실행한다. 출력은 별도 파일에 저장한다. 다음 새 고양이 이벤트의 웹 출현 표시와 ID를 찍는다. 웹에 “Domestic Cat 추적을 켜 줘”를 입력하고 함수 인자와 상태·LED를 함께 확인한다.
7. 장면 ③·④와 실제 서보 이동 중 `/api/performance`를 기록한다. 양축 한계, 복귀, 시연 파일명과 관측 ID는 [현장 결과표](FIELD_RESULTS.md)의 해당 칸에 기록한다. 장면별 조작은 [촬영표](CODEX_HANDOFF.md)를 따른다.

축마다 장착 상태에서 확인한 한계와 정면·수평 위치를 기록한다. 먼저 앱을 종료한다. 각 명령의 자리표시자를 해당 서보의 시작 펄스 및 허용 펄스 범위(µs)로 바꿔 실행한다. 입력한 시작값이 첫 PWM 명령이 된다.

```bash
.venv/bin/python -m observer.calibrate pan  --start-us START --min-us MIN --max-us MAX
.venv/bin/python -m observer.calibrate tilt --start-us START --min-us MIN --max-us MAX
.venv/bin/python -m observer --pi --calibration observer-data/calibration.json
```

`+`와 `-`는 기본 10 µs씩 움직인다. 간섭 전에 정한 왼쪽·위쪽 한계를 `n`, 정면·수평을 `h`, 오른쪽·아래쪽 한계를 `p`로 표시한다. `s`를 누르고 중앙에서 각 한계까지 측정한 각도를 입력한다. 두 번째 축을 저장하면 같은 파일에 두 축이 모두 들어간다. 이미 측정한 값이 있으면 `calibration.example.json`에 두 축 값을 채워 사용해도 된다. `--pwm-chip /sys/class/pwm/pwmchipN`으로 컨트롤러 자동 탐색을 재지정할 수 있다.

보정 파일로 앱을 시작하면 두 축은 측정한 복귀 위치로 먼저 이동하고 자동 추적은 OFF로 시작한다. “Domestic Cat을 추적해 줘”라고 요청하면 에이전트가 집고양이를 기존 조사 대상종 목록에 추가하고 자동 추적을 켠다. “집고양이 추적 멈춰 줘”라고 하면 자동 추적을 끄고 조사 대상종 목록을 유지한다. “집고양이 추적 멈춰줘 제거좀”은 Qwen 함수 호출 한 번으로 자동 추적을 끄고 집고양이를 조사 대상종에서 뺀다. 조사 대상종만 여러 개 추가하려면 “Domestic Cat과 Bobcat을 조사 대상종에 추가해 줘”, 목록에서 빼려면 “조사 대상종에서 Bobcat 지워줘”라고 요청한다. 각도는 정면·수평을 0°로 하는 명령 위치이며 물리적인 각도 센서 측정값은 별도로 기록한다.

조사 대상종에서 종을 빼는 동시에 다른 종을 넣으려면 “집 고양이 조사 대상종에서 지워주고 닭 조사 대상종에 등록해줘”라고 요청한다. Qwen이 `update_interest_species`를 호출하면 Python이 두 종을 검증하고 SQLite에 목록을 한 번에 저장한다.

자동 추적을 켠 상태에서 방향을 조정하면 마지막 버튼 입력 후 2초 동안 자동 이동을 쉬고 다시 대상을 찾는다. 추적 대상을 놓치면 팬과 틸트는 마지막 명령 위치에 그대로 머물고 영상 검출은 계속된다. 조사 대상종이 다시 검출되면 자동 추적을 재개한다. 가운데 원위치 버튼을 누르면 두 축이 보정 원점으로 이동한다.

펄스 폭만 실측한 장치는 보정 JSON의 최상위에 `"mode": "pulse"`를 지정한다. 각 축의 세 필드 `negative_us`, `home_us`, `positive_us`에 왼쪽·위쪽 한계, 복귀 위치, 오른쪽·아래쪽 한계를 넣는다. 복귀 위치는 한쪽 한계와 같아도 된다. 그 방향의 명령은 한계에서 멈춘다. 명령 펄스 폭(µs)은 MQTT 상태에서 확인할 수 있고 자동 추적 기록에도 저장한다. 기본 수동 이동과 영상 보정 한 단계는 최대 25 µs이고, 현장 상태를 보면서 조정한다.

동봉한 대시보드 시안 사진은 실제 NCNN 추론에서 `Bobcat`(밥캣)으로 검출됐다. 집고양이 추적 시연용 사진은 저장소 루트에서 `.venv/bin/python -m model_development.scripts.prepare_cat_demo`로 준비하거나 성공한 GitHub Actions 실행의 `domestic-cat-print` 아티팩트에서 받는다. 출처·이용 조건과 함께 제공되는 `ena24-*.jpg`를 인쇄하고, 대시보드의 관측 에이전트에 `Domestic Cat`을 조사 대상종으로 등록한다.

## 5. Qwen과 동시 실행 시험

다른 파이 터미널에서 아래 스크립트를 실행한다. 기존 `llama-server`가 있으면 재사용하고, 없으면 v1.1.0을 CPU에서 한 작업씩 빌드한다. 최초 실행 시 텍스트용 GGUF 약 533 MB를 받으며 응답 서버는 localhost:8081을 사용한다.

```bash
bash deploy/pi/run-qwen.sh
```

종별 요청에 YOLO 클래스명을 입력한다. “고양이”처럼 클래스가 확정되지 않으면 대시보드에서 표시된 후보 중 하나를 선택해 원래 요청을 다시 보낸다. 동물 관측과 관계없는 질문, 개인정보·기밀 자료·시스템 지시 요청은 앱에서 거절한다.

2GB 파이의 시연 기본값은 컨텍스트 1024토큰, CPU 2스레드, 배치 128, 마이크로배치 64다. llama.cpp의 추가 프롬프트 캐시는 끄고 컨텍스트 체크포인트는 2개로 제한한다. 2048토큰 조건을 다시 측정할 때는 실행 명령의 `QWEN_CONTEXT`를 2048로 바꾼다.

모델 생성 중 저장장치 읽기가 반복되면 llama.cpp b12774에서는 실행 명령에 `LLAMA_ARG_LOAD_MODE=none`을 주어 모델을 메모리로 직접 로드하는 조건을 시험할 수 있다. 파이에서 YOLO와 함께 실행한 일일 집계 요청 1회는 72.27초였다. 모델 로드가 끝난 뒤의 수치다.

앱은 사용자의 자연어 요청, 한국어 시스템 프롬프트와 함수 스키마를 로컬 Qwen API에 전달한다. 명확한 단일 요청에는 해당 스키마 하나를 보낸다. 시연용 llama.cpp는 `deploy/pi/qwen-tools.jinja`로 함수 호출 형식과 사용 가능한 스키마를 짧게 전달한다. Qwen이 도구와 인자를 제안하면 Python이 요청 의도와 인자를 확인한 뒤 실행한다. 대시보드에서 “오늘 Domestic Cat이 몇 번 나왔어?”와 “Domestic Cat 추적을 켜 줘”를 시험한다.

`GET /api/performance`로 Qwen 실행 전, 로드 후 대기 중, 응답 생성 중의 가용 RAM·스왑·영상 처리 FPS를 비교한다. `capture_to_servo_ms`는 프레임을 Python이 받은 시점부터 그 프레임에 따른 PWM 명령 쓰기가 끝날 때까지의 최근 평균이다. 모터가 실제로 회전을 마치는 시간은 별도 실측 대상이다. 물리적 이동 명령 표본이 없으면 지연은 null이다.

### 실기 검증 및 결과 기록

Qwen 실행 전의 기준값은 관측 앱을 실행한 상태에서 `curl -fsS http://127.0.0.1:8080/api/performance`로 기록한다. 이후 Qwen을 기동하고 파이의 다른 터미널에서 다음 명령을 실행한다.

```bash
.venv/bin/python deploy/pi/check_runtime.py > observer-data/runtime-check.json
cat observer-data/runtime-check.json
```

검증기는 실기 대시보드에서 연속된 MJPEG 프레임을 디코딩하고, 브라우저와 같은 MQTT WebSocket 포트에서 새 센서 측정값을 받아 저장 이력과 대조한다. 이어 llama.cpp가 계획한 Q4_K_M 파일을 로드했는지 확인하고 어제의 집고양이 출현 횟수를 에이전트에 묻는다. 응답의 실제 도구 이름, 날짜, 종, 횟수를 관측 목록과 대조한다. 결과 JSON에는 Qwen 로드 후와 요청 중의 성능 표본, 응답 시간이 포함된다. 실패하면 종료 코드는 1이며 JSON의 `error`에서 원인을 확인한다.

팬·틸트 실측은 보정 파일을 적용한 뒤 별도로 진행한다. 집고양이로 검출된 사진을 좌우·상하로 움직이며 집중 추적과 중앙 복귀를 확인하고, 본체 버튼을 눌러 LED와 웹 상태가 함께 바뀌는지 확인한다. 모터 반응, 사진 가림 후 복귀와 한계 각도는 실물에서 확인한 결과를 설계서에 기록한다.
