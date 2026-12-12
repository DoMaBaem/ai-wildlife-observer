# AI 기반 생태 관측 시스템

한성대학교 **모바일&스마트시스템** 미니프로젝트다. Raspberry Pi 4(2 GB)에서 동물의 출현을 기록하고 조사 대상종을 추적한다. 관측 앱, 동물 검출 모델 학습 노트북, 최종 가중치와 평가 결과를 포함한다.

## 저장소 구조와 제출 파일

| 경로 | 파일 용도 |
| --- | --- |
| [observer/](observer/) | `python -m observer`로 시작하는 통합 앱. `observer/__main__.py`가 장치, MQTT 클라이언트, Flask를 연결한다. |
| [deploy/pi/](deploy/pi/) | 파이 설치와 실행 명령, 현장 시험 결과, [시연 장치의 실측 보정 JSON](deploy/pi/calibration.measured.json). |
| [model_development/](model_development/) | `training/`은 학습 노트북, `evaluation/`은 평가 결과, `scripts/`는 NCNN 변환과 시연 사진 준비를 맡는다. `models/`에는 학습된 가중치와 파이에서 불러오는 NCNN 모델이 있다. |
| [.github/workflows/](.github/workflows/) | GitHub Actions 테스트와 모델 변환 설정. |

보고서에 실행 코드를 첨부할 때는 시연에 사용한 Git 커밋과 `observer/`, `deploy/pi/`를 함께 기록한다. 학습을 설명할 때는 `model_development/training/`과 `model_development/evaluation/`을 참고한다. SQLite, 관측 사진, Qwen 모델 캐시는 실행 환경의 `observer-data/`에 저장된다.

## 1차 촬영 버전 실행

촬영 장치에서는 저장소 루트에서 다음 명령을 사용한다. 시작하면 팬·틸트가 보정 원점으로 이동한다.

```bash
cd ~/final/ai-wildlife-observer
./deploy/pi/run-demo.sh
```

노트북에서 터미널에 출력된 대시보드 주소를 연다. 종료할 때는 같은 폴더에서 `./deploy/pi/run-demo.sh stop`을 실행한다. 실행기는 홈 가상환경 `~/.venv`, 브로커 설정 `~/mos.conf`, 저장소의 실측 서보 보정값을 사용한다. [촬영 버전의 성능 측정과 확인된 제한](deploy/pi/FIELD_RESULTS.md)

## Raspberry Pi에서 최초 설치

파이에서 Codex로 설치와 실기 시연을 이어갈 때는 [실기 인계 문서와 복사용 프롬프트](deploy/pi/CODEX_HANDOFF.md)를 사용한다.

```bash
git clone --branch pi/field-demo-20261129 https://github.com/DoMaBaem/ai-wildlife-observer.git
cd ai-wildlife-observer
bash deploy/pi/setup.sh
```

카메라·I²C·SPI와 Mosquitto를 설정하고 `.venv/bin/python -m observer`로 실행한다. 기본 모드는 라즈베리파이 실기이며 `--pi`로 명시할 수도 있다. 노트북 브라우저에서 OV5647 영상, HTU21D·MCP3202 측정값과 관측 기록을 확인한다. 측정한 서보 보정 파일을 지정하면 GPIO13·18 팬·틸트와 본체 버튼 자동 추적을 사용할 수 있다. 로컬 Qwen 서버는 `bash deploy/pi/run-qwen.sh`로 기동한다. [파이 배선·설치, 보정과 실기 검증 방법](deploy/pi/README.md)

## 로컬에서 관측 앱 실행

Python 3.11 이상을 사용한다. 저장소 루트에서 다음을 실행하고 브라우저에서 `http://127.0.0.1:8080`을 연다.

```bash
python -m pip install -r observer/requirements.txt
python -m observer --demo
```

- 모의 카메라, 센서, 서보와 함께 Flask 대시보드, SQLite 기록, 조사 대상종 설정, 자동 추적, 가림 뒤 자세 유지, 수동 이동과 원위치 복귀, 센서 이력과 에이전트 함수 호출을 확인할 수 있다.
- 관측 에이전트에 “Domestic Cat과 Bobcat을 조사 대상종에 추가해 줘”라고 요청한 뒤 자동 추적을 켜면 검출 박스와 추적 ID가 표시된다. 자동 추적을 꺼도 출현 기록을 누적한다. “오늘 Domestic Cat이 몇 번 나왔어?” 또는 “오늘 Domestic Cat이 나왔으면 다음에 나타날 때 알려줘”로 기록 조회와 조건부 출현 표시를 시험할 수 있다.
- 기본 저장 폴더는 파이 실기의 경우 `observer-data/`, 모의 장치는 `observer-data/demo/`, 파일 영상은 `observer-data/video/`이다. 별도의 측정에는 `--data-dir`로 새 폴더를 지정한다. PC 개발 모드에서는 Chart.js와 브라우저의 Paho MQTT 라이브러리를 CDN에서 읽는다.

### 동영상 파일에서 실제 검출·추적

```bash
python -m pip install -r observer/requirements-video.txt
python -m observer --video-file example.mp4 --data-dir observer-data/video
```

기본 모델 경로는 `model_development/models/best_ncnn_model`이다. YOLO26n NCNN과 ByteTrack을 동영상 프레임에 적용하며 센서와 서보 출력은 모의 입력으로 유지한다.

### MQTT 또는 Qwen 연결

Mosquitto에 TCP 1883과 WebSocket 9001 리스너를 열고 `--mqtt`를 지정하면 Python과 브라우저에서 각각 Paho를 사용한다. 같은 컴퓨터에서 시험할 때는 `mosquitto -c observer/mosquitto.dev.conf`로 브로커를 시작한다.

llama.cpp의 로컬 서버를 chat template 사용 설정으로 실행한 뒤 `--llama-url http://127.0.0.1:8081`을 지정하면 Qwen이 함수를 선택하고 Python이 인자를 검증해 실행한다. 모델 서버 없이 시연할 때는 대시보드에 **모의 에이전트**로 표시된다.

| 용도 | 인터페이스 |
| --- | --- |
| 카메라 영상 | `GET /video` · MJPEG |
| 관측 기록 | `GET /api/observations?date=YYYY-MM-DD&species=Domestic%20Cat` |
| 센서 이력 | `GET /api/sensors/history` · `period`에 `live`, `day`, `week`, `month` 중 하나 지정 |
| 자연어 요청 | `POST /api/agent` · `{"message":"오늘 Domestic Cat이 몇 번 나왔어?"}` |
| MQTT 제어와 상태 | `wildlife/cmd`, `wildlife/state` · QoS 1, 상태만 Retain |
| MQTT 센서와 출현 | `wildlife/telemetry` · QoS 0, `wildlife/appearance` · QoS 1 |

파이에서 관측 앱과 Qwen을 실행한 뒤 `.venv/bin/python deploy/pi/check_runtime.py`로 카메라 영상, 센서 MQTT와 저장 이력, Qwen의 실제 조회 결과를 검증한다. 검사 결과 JSON에는 추론 요청 중의 가용 RAM, 스왑, 추적 FPS와 서보 명령 지연도 포함된다.

### 테스트

```bash
python -m unittest discover -s observer/tests -v
```

## 검출 성능

최종 PyTorch 체크포인트 `model_development/models/best.pt`를 입력 크기 640으로 평가했다. 지표는 21개 클래스의 전체 결과이며 값이 클수록 좋다.

| 데이터 | 이미지 | 정답 박스 | Precision | Recall | mAP@0.50 | mAP@0.50:0.95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 검증(VAL) | 885 | 923 | 88.40% | 82.76% | 88.98% | 67.03% |
| 테스트(TEST) | 879 | 933 | 91.99% | 83.85% | 89.91% | 63.76% |

[평가 원본 CSV](model_development/evaluation/final_metrics.csv) · [체크포인트 선택 기록](model_development/evaluation/selected_candidate.json)

## 학습 재현

[학습 노트북](model_development/training/ENA24_YOLO26n_T4_Final.ipynb)을 Colab에서 열고 GPU 런타임으로 실행한다. 데이터 준비, 분할, 학습, 검증·테스트 평가를 순서대로 실행할 수 있다. 원래 학습 로그와 결과 그래프가 들어 있다.

- [ENA24-detection](https://lila.science/datasets/ena24detection/)의 카메라 트랩 이미지 중 21개 동물 클래스를 사용했다. 같은 촬영 그룹이 여러 분할에 걸치지 않도록 했으며, 목표 분할은 80/10/10이다.
- COCO 사전학습 YOLO26n을 Tesla T4에서 파인튜닝했다. 최대 120 epoch, 조기 종료 patience 18로 설정했고 64 epoch에서 종료했다.
- AdamW, 배치 16, 초기 학습률 0.001, cosine 스케줄러를 사용했다. 전체 설정은 [학습 설정표](model_development/evaluation/training_settings.csv)와 [실험 설정](model_development/training/experiment_config.json)에 있다.

## NCNN 변환과 이미지 추론

저장소 루트에서 CPU로 변환한다. 변환 코드는 NCNN 파일을 만들고, 샘플 입력으로 한 번 실행해 클래스 매핑을 확인한다.

```bash
python -m pip install -r requirements-export.txt
python model_development/scripts/export_ncnn.py model_development/models/best.pt
```

내보낸 `model_development/models/best_ncnn_model/` 폴더 전체를 Raspberry Pi 저장소의 같은 경로에 둔다. 해당 폴더의 `.param`, `.bin`, `metadata.yaml`을 함께 둔다. Raspberry Pi에서 Ultralytics와 NCNN을 설치한 환경에서 아래처럼 이미지 한 장을 테스트할 수 있다.

```bash
yolo predict model=model_development/models/best_ncnn_model source=example.jpg imgsz=640 device=cpu
```

[Ultralytics NCNN 내보내기 문서](https://docs.ultralytics.com/integrations/ncnn)
