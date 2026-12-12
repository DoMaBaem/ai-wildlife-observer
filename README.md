<p align="center">
  <img src="docs/images/observer.svg" width="100%" alt="AI Wildlife Observer — Raspberry Pi 4에서 YOLO26n과 ByteTrack으로 팬·틸트 카메라를 제어하는 생태 관측 시스템">
</p>

<p align="center">
  <strong>카메라에 나타난 동물을 기록하고, 조사자가 지정한 종을 따라 촬영합니다.</strong><br>
  Raspberry Pi 4 한 대에서 동물 검출부터 카메라 제어, 한국어 관측 기록 조회까지 처리합니다.
</p>

<p align="center">
  <a href="https://github.com/DoMaBaem/ai-wildlife-observer/actions/workflows/observer-test.yml"><img src="https://github.com/DoMaBaem/ai-wildlife-observer/actions/workflows/observer-test.yml/badge.svg?branch=main" alt="Observer tests"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-356B89?logo=python&amp;logoColor=white" alt="Python 3.11 이상">
  <img src="https://img.shields.io/badge/YOLO26n-NCNN-28745D" alt="YOLO26n NCNN">
  <img src="https://img.shields.io/badge/Qwen3.5-0.8B-7262A6" alt="Qwen3.5 0.8B">
  <img src="https://img.shields.io/badge/MQTT-WebSocket-23676B?logo=mqtt&amp;logoColor=white" alt="MQTT over WebSocket">
</p>

<p align="center">
  <a href="#관측-화면">관측 화면</a> ·
  <a href="#빠른-시작">빠른 시작</a> ·
  <a href="#시스템-구조">시스템 구조</a> ·
  <a href="#성능과-한계">성능과 한계</a> ·
  <a href="hardware/pan-tilt-v1/">팬·틸트 STL</a>
</p>

## 관측 화면

![밥캣에 검출 상자가 표시되고, 오른쪽에는 닭만 조사 대상종으로 등록된 대시보드](docs/images/dashboard.webp)

**밥캣을 찾았는데 왜 카메라는 대기할까요?** 이 화면에서는 닭만 조사 대상종으로 등록했습니다. 밥캣의 출현 시각과 사진은 저장하지만 카메라는 닭이 나타날 때까지 기다립니다.

관측 에이전트에 `밥캣을 조사 대상종에 등록해줘`라고 입력하면 추적 대상에 밥캣이 추가됩니다. 자동 추적을 켠 상태에서 밥캣이 움직이면 두 서보가 카메라를 좌우로 돌리고 위아래로 조절합니다.

| 정면에서 관측 | 오른쪽으로 이동한 대상을 추적 |
| :---: | :---: |
| ![장치 정면에 밥캣 사진을 띄운 태블릿을 둔 모습](docs/images/pan-start.webp) | ![태블릿을 오른쪽으로 옮기자 팬이 회전한 모습](docs/images/pan-follow.webp) |

*실내에서 태블릿에 띄운 동물 사진을 움직여 카메라의 반응을 확인했습니다.*

![온도, 습도, 상대 밝기를 실시간으로 보여 주는 대시보드 그래프](docs/images/telemetry.webp)

- **환경 센서** · 온도, 습도, 상대 밝기를 실시간 또는 일·주·월 단위로 확인합니다.
- **관측 기록** · 날짜와 종으로 검색하고, 첫 출현 사진과 최초·마지막 관측 시각, 자동 추적 여부를 확인합니다.
- **카메라 제어** · 웹과 본체 버튼으로 자동 추적을 전환합니다. 웹에서는 방향을 직접 조절하거나 원위치로 복귀할 수 있습니다.

## 빠른 시작

### PC에서 대시보드 체험

Python 3.11 이상이 필요합니다. `--demo`는 예제 장면과 가상 센서, 모의 에이전트를 사용하므로 카메라나 모델 서버 없이 실행할 수 있습니다.

```bash
git clone https://github.com/DoMaBaem/ai-wildlife-observer.git
cd ai-wildlife-observer
python -m venv .venv
source .venv/bin/activate
python -m pip install -r observer/requirements.txt
python -m observer --demo
```

Windows PowerShell에서는 가상환경 활성화 명령을 `.\.venv\Scripts\Activate.ps1`로 바꿉니다.

브라우저에서 [대시보드](http://127.0.0.1:8080/)를 열고 아래 순서로 확인해 보세요. 데모 장면에는 집고양이가 주기적으로 나타납니다.

| 순서 | 조작 | 확인할 결과 |
| :---: | --- | --- |
| 1 | `Domestic Cat을 조사 대상종에 추가해 줘` | 조사 대상종 목록에 집고양이 등록 |
| 2 | **자동 추적** 켜기 | 집고양이가 보일 때 추적 ID 표시 |
| 3 | `오늘 Domestic Cat이 몇 번 나왔어?` | 오늘의 출현 건수 조회. 기록이 있으면 마지막 관측 시각도 표시 |
| 4 | **관측 기록**에서 날짜를 선택하고 **보기** 클릭 | 최초 출현 사진 열기 |

<details>
<summary><strong>동영상 파일에 실제 YOLO26n과 ByteTrack 적용하기</strong></summary>

저장소에 포함된 [NCNN 모델](model_development/models/best_ncnn_model/)을 사용합니다. `example.mp4`를 분석할 영상 경로로 바꾸세요. 센서와 서보는 모의 장치를 사용합니다.

```bash
python -m pip install -r observer/requirements-video.txt
python -m observer --video-file example.mp4 --data-dir observer-data/video
```

</details>

### Raspberry Pi 4에서 실행

**처음 설치한다면** 64비트 Raspberry Pi OS에서 저장소를 복제하고 루트에서 아래 명령을 실행합니다. 이후 [배선·통신 설정과 서보 보정 가이드](deploy/pi/README.md)에 따라 카메라, I²C, SPI, PWM과 Mosquitto를 준비합니다.

```bash
bash deploy/pi/setup.sh
```

**설정이 끝난 시연 장치**에서는 다음 명령으로 Mosquitto, Qwen, 관측 앱을 순서대로 시작합니다. 터미널에 출력된 주소를 같은 네트워크의 브라우저에서 엽니다.

> [!IMPORTANT]
> `setup.sh`는 저장소 안에 `.venv`를 만듭니다. [시연 실행기](deploy/pi/run-demo.sh)는 홈의 `~/.venv`와 `~/mos.conf`, 미리 준비한 Qwen GGUF와 `llama-server`를 사용합니다. 실행 시 카메라가 [시연 장치의 보정 원점](deploy/pi/calibration.measured.json)으로 이동하므로 다른 장치에서는 먼저 축별 이동 범위를 확인하세요.

```bash
./deploy/pi/run-demo.sh
```

종료할 때는 같은 폴더에서 `./deploy/pi/run-demo.sh stop`을 실행합니다. 관측 DB와 사진은 기본적으로 `observer-data/pi-demo/`에 저장됩니다.

## 시스템 구조

```mermaid
flowchart LR
    UI["웹 대시보드"]
    subgraph Pi["Raspberry Pi 4 · 2 GB"]
        Web["Flask"]
        Broker["Mosquitto"]
        App["Python 관측 앱<br/>YOLO26n · ByteTrack · 관측 에이전트"]
        Web <-->|영상 · 기록 · 자연어 요청| App
        Broker <-->|MQTT · 1883| App
        App <-->|함수 선택 · 8081| LLM["Qwen3.5 · llama.cpp"]
        App <-->|기록 저장 및 조회| DB[("SQLite")]
    end
    UI <-->|HTTP · 8080| Web
    UI <-->|WebSocket · 9001| Broker
    Devices["카메라 · 센서"] -->|영상 · 측정값| App
    App -->|PWM| Motors["팬·틸트 서보"]
```

**Qwen**이 자연어 요청에 맞는 함수를 고르면 **Python**이 인자를 검증하고 조회나 설정 변경을 수행합니다. 카메라의 이동량은 추적 루프가 검출 상자의 중심과 화면 중앙의 차이로 계산합니다.

<details>
<summary><strong>하드웨어와 BCM GPIO 배선</strong></summary>

| 부품 | 연결 | 역할 |
| --- | --- | --- |
| OV5647 | CSI | 640 × 480 영상 수집 |
| HTU21D | GPIO2, 3 | 온도·습도 측정 |
| CdS + MCP3202 | GPIO9, 10, 11, 12 | CH0 조도 측정, CS는 GPIO12 |
| 서보 2개 | GPIO13, 18 | 팬과 틸트의 하드웨어 PWM 제어 |
| 버튼 | GPIO21 | 자동 추적 전환 |
| 상태 LED | GPIO6 | 자동 추적을 끄면 점등, 켜면 소등 |

[팬·틸트 설계와 원작자 정보](hardware/pan-tilt-v1/README.md) · [출력용 STL 파일](hardware/pan-tilt-v1/STL/) · [축별 보정값](deploy/pi/calibration.measured.json)

</details>

<details>
<summary><strong>HTTP API와 MQTT 토픽</strong></summary>

| 인터페이스 | 용도 |
| --- | --- |
| `GET /video` | 실시간 MJPEG 영상. `?view=detections`로 분석한 프레임만 확인 |
| `GET /api/observations?date=YYYY-MM-DD&species=Domestic%20Cat` | 날짜와 종으로 출현 기록 조회 |
| `GET /api/sensors/history?period=live` | 센서 이력 조회. `live`, `day`, `week`, `month` 지원 |
| `POST /api/agent` | 한국어 요청 전달. 예시 `{"message":"오늘 Domestic Cat이 몇 번 나왔어?"}` |
| `GET /api/performance` | 처리 속도, 서보 명령 지연, 메모리 사용 현황 |
| `wildlife/cmd` → `wildlife/state` | 제어 명령과 적용 상태. QoS 1, 상태만 Retain |
| `wildlife/telemetry` | 센서 측정값 발행. QoS 0 |
| `wildlife/appearance` | 출현 표시를 켠 조사 대상종의 새 출현 이벤트. 자동 추적 중에 발행하며 QoS 1 사용 |

Python 앱은 MQTT TCP 1883, 브라우저는 MQTT over WebSocket 9001을 사용합니다. PC에서는 별도 터미널에서 `mosquitto -c observer/mosquitto.dev.conf`를 실행하고 앱에 `--mqtt`를 추가합니다.

Qwen은 [실행 스크립트](deploy/pi/run-qwen.sh)로 준비한 로컬 서버에서 동작합니다. PC에서 서버를 연결하려면 앱 실행 시 `--llama-url http://127.0.0.1:8081`을 추가합니다.

</details>

## 성능과 한계

### 동물 검출

[ENA24-detection](https://lila.science/datasets/ena24detection/)의 동물 21개 클래스로 학습한 [YOLO26n 가중치](model_development/models/best.pt)를 640 × 640 입력으로 평가했습니다.

| 데이터 | 이미지 | 정답 박스 | Precision | Recall | mAP@50 | mAP@50–95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 검증 | 885 | 923 | 88.40% | 82.76% | 88.98% | 67.03% |
| **테스트** | **879** | **933** | **91.99%** | **83.85%** | **89.91%** | **63.76%** |

[평가 결과 CSV](model_development/evaluation/final_metrics.csv) · [검증 지표 그래프](model_development/evaluation/wildlife_validation_metrics.png) · [손실 곡선](model_development/evaluation/wildlife_loss_curves.png)

### Raspberry Pi 실측

Raspberry Pi 4에서 자동 추적을 끄고 집고양이 출현 횟수를 Qwen에 물었습니다. 영상 전송과 추론을 분리하고, 질문에 필요한 함수만 모델에 전달한 결과입니다.

| 측정 항목 | 변경 전 | 변경 후 |
| --- | ---: | ---: |
| 응답 대기 중 대시보드 영상 수신 | 0.64 FPS | **11.93 FPS** |
| 같은 구간의 YOLO 처리 속도 중앙값 | 0.73 FPS | **0.94 FPS** |
| 질문 전송부터 응답까지 | 74.97초 | **43.04초** |

전후 각 1회 측정했습니다. 화면은 초당 약 12번 갱신되지만 검출 결과는 약 1초마다 갱신됩니다. 빠르게 움직이는 동물은 상자와 실제 위치가 어긋날 수 있습니다.

- **인식 범위** · 학습한 21개 클래스만 조사 대상종으로 지정할 수 있습니다.
- **출현 횟수** · 관측 기록 건수를 셉니다. 같은 개체가 시야에서 사라졌다 돌아오면 별도 기록으로 남을 수 있습니다.
- **조건부 출현 표시** · [실기 시험](deploy/pi/FIELD_RESULTS.md)에서 기록 조회 후 다음 출현 표시를 설정하는 두 번째 함수 호출은 실패했습니다.

<details>
<summary><strong>학습 재현과 NCNN 변환</strong></summary>

[Colab 노트북](model_development/training/ENA24_YOLO26n_T4_Final.ipynb)에서 데이터 준비, 분할, 학습, 평가를 차례로 실행합니다. 같은 촬영 그룹을 한 분할에 두고 학습 7,025장, 검증 885장, 테스트 879장을 사용했습니다.

COCO 사전 학습 가중치에서 시작해 Tesla T4로 학습했습니다. AdamW, 배치 16, 초기 학습률 0.001, 코사인 스케줄을 사용했습니다. 최대 120에포크 중 46번째 가중치를 선택했고, 18에포크 동안 검증 성능이 개선되지 않아 64번째에 종료했습니다.

[학습 설정표](model_development/evaluation/training_settings.csv) · [실험 설정](model_development/training/experiment_config.json) · [가중치 선택 기록](model_development/evaluation/selected_candidate.json)

저장소에 배포용 NCNN 모델이 포함되어 있습니다. 다시 변환할 때는 기존 폴더와 겹치지 않는 새 출력 경로를 지정합니다.

```bash
python -m pip install -r requirements-export.txt
python model_development/scripts/export_ncnn.py model_development/models/best.pt --output-dir observer-data/export/best_ncnn_model
```

이미지 한 장을 시험하려면 `observer/requirements-video.txt`를 설치하고 아래 명령에서 파일 경로를 바꿉니다.

```bash
yolo predict model=model_development/models/best_ncnn_model source=example.jpg imgsz=640 device=cpu
```

[Ultralytics NCNN 변환 문서](https://docs.ultralytics.com/integrations/ncnn)

</details>

## 코드 둘러보기

| 경로 | 내용 |
| --- | --- |
| [observer/](observer/) | [실행 진입점](observer/__main__.py), [검출·추적](observer/vision.py), [팬·틸트 제어](observer/control.py), [관측 에이전트](observer/agent.py) |
| [observer/static/](observer/static/) | [대시보드 HTML](observer/templates/dashboard.html)과 연결된 [JavaScript](observer/static/dashboard.js), [센서 이력 처리](observer/static/live-history.mjs) |
| [deploy/pi/](deploy/pi/) | 설치 및 실행 스크립트, [실기 측정 기록](deploy/pi/FIELD_RESULTS.md), [장치 인계 문서](deploy/pi/CODEX_HANDOFF.md) |
| [hardware/](hardware/) | 3D 프린팅용 팬·틸트 부품과 치수, 원작자 정보 |
| [model_development/](model_development/) | YOLO 학습, 성능 평가, 모델 변환 및 배포 가중치 |
| [observer/tests/](observer/tests/) | [GitHub Actions](.github/workflows/observer-test.yml)에서 실행하는 앱과 대시보드 테스트 |

```bash
python -m unittest discover -s observer/tests -v
node --test observer/tests/dashboard.test.mjs
```

실제 파이에서 앱과 Qwen을 실행한 뒤 [check_runtime.py](deploy/pi/check_runtime.py)로 카메라, 센서, MQTT, SQLite와 자연어 조회를 함께 검사할 수 있습니다.

---

한성대학교 모바일&스마트시스템 미니프로젝트 · **AI 기반 생태 관측 시스템**
