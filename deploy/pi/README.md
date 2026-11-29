# Raspberry Pi 4에서 실행

대상은 64비트 Raspberry Pi OS, OV5647 카메라, HTU21D, MCP3202와 GPIO 직결 팬·틸트 서보다. 아래 명령은 저장소 루트에서 실행한다.

## 1. 최초 설치

```bash
git clone --branch feature/observer-local-app https://github.com/DoMaBaem/ai-wildlife-observer.git
cd ai-wildlife-observer
bash deploy/pi/setup.sh
```

설치 스크립트는 시스템 Python과 호환되는 Picamera2, GPIO 및 통신 패키지를 apt로 설치하고, 시스템 패키지를 볼 수 있는 가상환경에 모델 실행 패키지를 설치한다. 대시보드에서 사용하는 Chart.js와 Paho JavaScript도 이때 받아 파이가 직접 제공한다.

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

이미 Python용 TCP 1883과 노트북 브라우저용 WebSocket 9001 리스너가 설정되어 있으면 기존 브로커를 사용한다. 새로 구성하는 경우 격리된 시연 LAN에서 다음 설정 파일을 설치한다. 설정은 TCP를 로컬호스트에, 익명 WebSocket 리스너를 LAN에 연다.

```bash
sudo install -m 644 deploy/pi/mosquitto.conf /etc/mosquitto/conf.d/wildlife-observer.conf
sudo systemctl restart mosquitto
.venv/bin/python -m observer --pi
```

노트북에서 `http://<파이-IP>:8080`을 연다. 이 모드는 실제 프레임을 Picamera2에서 가져와 NCNN·ByteTrack으로 처리하고 HTU21D와 MCP3202 측정값을 SQLite에 저장한다. 서보 보정 전에는 영상, 검출 기록, 센서, 웹 통신을 확인할 수 있다. 화면의 영상은 자동 추적 OFF에서 원본으로 표시되며, 검출된 개체는 관측 기록 표에 나타난다. 이때 LED는 켜지고 서보 출력은 비활성이다.

## 4. 팬·틸트 보정과 추적

축마다 장착 상태에서 확인한 한계와 정면·수평 위치를 기록한다. 먼저 앱을 종료한다. 각 명령의 자리표시자를 해당 서보의 시작 펄스 및 허용 펄스 범위(µs)로 바꿔 실행한다. 입력한 시작값이 첫 PWM 명령이 된다.

```bash
.venv/bin/python -m observer.calibrate pan  --start-us START --min-us MIN --max-us MAX
.venv/bin/python -m observer.calibrate tilt --start-us START --min-us MIN --max-us MAX
.venv/bin/python -m observer --pi --calibration observer-data/calibration.json
```

`+`와 `-`는 기본 10 µs씩 움직인다. 간섭 전에 정한 왼쪽·위쪽 한계를 `n`, 정면·수평을 `h`, 오른쪽·아래쪽 한계를 `p`로 표시한다. `s`를 누르고 중앙에서 각 한계까지 측정한 각도를 입력한다. 두 번째 축을 저장하면 같은 파일에 두 축이 모두 들어간다. 이미 측정한 값이 있으면 `calibration.example.json`에 두 축 값을 채워 사용해도 된다. `--pwm-chip /sys/class/pwm/pwmchipN`으로 컨트롤러 자동 탐색을 재지정할 수 있다.

보정 파일로 앱을 시작하면 두 축은 측정한 복귀 위치로 먼저 이동하고 자동 추적은 OFF로 시작한다. 웹에서 관심종을 선택한 뒤 웹 또는 본체 버튼으로 자동 추적을 켠다. 각도는 정면·수평을 0°로 하는 명령 위치이며 물리적인 각도 센서 측정값은 별도로 기록한다.

동봉한 대시보드 시안 사진은 실제 NCNN 추론에서 `Bobcat`(밥캣)으로 검출됐다. 해당 사진으로 추적 동작을 시연할 때는 밥캣을 선택한다. 집고양이 추적 시연에는 실제 모델 출력이 `Domestic Cat`인 사진을 사용한다.

## 5. Qwen과 동시 실행 시험

다른 파이 터미널에서 아래 스크립트를 실행한다. 기존 `llama-server`가 있으면 재사용하고, 없으면 v1.1.0을 CPU에서 한 작업씩 빌드한다. 최초 실행 시 텍스트용 GGUF 약 533 MB를 받으며 응답 서버는 localhost:8081을 사용한다.

```bash
bash deploy/pi/run-qwen.sh
```

앱은 Qwen 요청이 들어올 때 로컬 API를 호출한다. 대시보드에서 “오늘 고양이가 몇 번 나왔어?”와 “고양이 추적을 켜 줘”를 시험한다. 재실행 시 `QWEN_CONTEXT=1024 bash deploy/pi/run-qwen.sh`처럼 컨텍스트를 조절할 수 있다.

`GET /api/performance`로 Qwen 실행 전, 로드 후 대기 중, 응답 생성 중의 가용 RAM·스왑·영상 처리 FPS를 비교한다. `capture_to_servo_ms`는 프레임을 Python이 받은 시점부터 그 프레임에 따른 PWM 명령 쓰기가 끝날 때까지의 최근 평균이다. 모터가 실제로 회전을 마치는 시간은 별도 실측 대상이다. 물리적 이동 명령 표본이 없으면 지연은 null이다.
