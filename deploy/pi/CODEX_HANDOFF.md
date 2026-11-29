# Raspberry Pi 4 실기 시연 인계

## 파이의 Codex에 붙여 넣을 프롬프트

```text
지금 접속한 Raspberry Pi 4(2GB)에서 ‘AI 기반 생태 관측 시스템’을 프로젝트 제안서대로 설치하고, 실제 장치로 시연할 수 있는 상태까지 완성해 줘. 명령 실행, 오류 수정, 재시험까지 직접 진행해 줘.

[기준 자료]
GitHub 저장소 (기준 브랜치 main)
https://github.com/DoMaBaem/ai-wildlife-observer
Google Docs 프로젝트 제안서
https://docs.google.com/document/d/19i4yuhPE3yJJsABkddty688AdEwYG3FEbSUKz_KhCE0/edit
파이 실기 인계 문서
https://github.com/DoMaBaem/ai-wildlife-observer/blob/main/deploy/pi/CODEX_HANDOFF.md
설치·배선·보정 명령
https://github.com/DoMaBaem/ai-wildlife-observer/blob/main/deploy/pi/README.md

[1. 현재 상태]
제안서 2.1절에서 배선을, 4.1~4.8절에서 동작을, 5.1~5.4절에서 시연·측정 항목을 확인해. 보드 모델과 OS, Git 브랜치·커밋·미커밋 변경, 기존 서비스, 관측 DB와 보정 파일부터 확인해. 복제본이 없으면 저장소를 clone해. 기존 관측 기록을 보존하고 이번 시연에는 새 데이터 폴더를 써. Google Docs를 열 수 없으면 접근 오류를 알려주고, 저장소 인계 문서로 확인 가능한 작업은 계속해.

[2. 카메라·센서·웹]
먼저 서보 보정 파일 없이 실기 앱을 실행해. OV5647의 실제 MJPEG 영상, HTU21D 온습도, MCP3202 조도, SQLite 저장을 확인해. 노트북에서 http://<파이-IP>:8080/ 하나를 열어 영상·센서·제어·기록을 확인해. 파이의 Mosquitto에 Python은 TCP 1883, 브라우저는 WebSocket 9001로 접속해야 해. 실시간·일·주·월 그래프, 재접속 후 최근 20개 측정값, 날짜·종별 관측 요약도 시험해.

[3. 선택 추적과 서보]
기존 실측 보정값을 확인해. 보정이 필요하면 내가 기구를 보면서 GPIO13 팬과 GPIO18 틸트를 한 축씩 시험하도록 안내해. 양 끝·원점의 펄스 폭, 방향, 원점 복귀 여부를 기록해. 보정 파일로 시작하면 서보가 원위치로 움직이므로 먼저 알려줘. Domestic Cat으로 검출되는 인쇄 사진을 실제 카메라 앞에서 이동·가림·재등장시켜 NCNN과 ByteTrack, 대상 유지·재탐색·중앙 복귀를 확인해. 추적 OFF에서도 영상과 일반 출현 기록은 계속되고, 추적한 개체에만 서보 상세가 저장돼야 해. 본체 버튼과 웹 양쪽에서 전환해 OFF일 때 LED가 켜지고 ON일 때 꺼지는지 확인해.

[4. 실제 Qwen 함수 호출]
파이에서 llama.cpp와 Qwen3.5-0.8B Q4_K_M을 컨텍스트 2048, CPU 2스레드로 실행해. /api/agent에서 한국어 시스템 프롬프트와 함수 스키마가 실제 모델에 전달되는지, Python이 함수명·날짜·종·인자를 검증하는지 확인해. 각 요청의 provider, calls, SQLite 또는 장치 상태를 대조해.
- “오늘 고양이가 몇 번 나왔어?” → get_daily_summary 결과가 실측 DB와 일치해야 해.
- “오늘 고양이가 나왔으면 다음에 나타날 때 알려줘” → 출현 0건이면 조회만 하고 알림은 꺼져 있어야 해. 실제 사진으로 첫 출현을 기록한 뒤 같은 요청을 보내면 조회 다음에 set_alert가 실행되고, 새 출현 이벤트에서 웹 알림이 한 번 떠야 해.
- “고양이 추적을 켜 줘” → set_tracking으로 관심종과 자동 추적 상태가 바뀌고, 서보 각도는 영상 제어 코드가 계산해야 해.

[5. 완료 기준과 인계]
deploy/pi/check_runtime.py를 실행해. Qwen 기동 전·로드 후 대기·요청 처리 중의 가용 RAM, 스왑, FPS를 같은 조건으로 비교해. 실제 서보 명령이 발생한 구간에서 캡처→명령 지연을 재고 Qwen 응답 시간도 기록해. 2GB에서 부족하면 컨텍스트를 먼저 1024로 줄여 재측정해. 실패한 항목은 로그로 원인을 찾아 수정하고 재시험해. 내가 사진을 들거나 버튼·서보를 확인해야 할 때만 필요한 동작을 구체적으로 요청해.

끝나면 ‘항목 / 실행 조건·명령 / 기대 결과 / 실제 측정값·증거 / 통과·실패·미측정’ 표를 남겨 줘. GitHub CI 결과와 파이 실측 결과는 구분해. 코드 수정과 결과 요약은 별도 브랜치로 푸시하고 PR 링크를 줘.
```

[프로젝트 제안서](https://docs.google.com/document/d/19i4yuhPE3yJJsABkddty688AdEwYG3FEbSUKz_KhCE0/edit) · [파이 설치·보정 안내](README.md)

## 시작 위치

기존 복제본에서는 `git status --short --branch`, `git remote -v`, `git log -1 --oneline`으로 먼저 작업 상태를 확인한다. 새 복제본은 다음과 같이 준비한다. 권한이 필요한 저장소는 파이 사용자의 GitHub 자격 증명으로 접근한다.

```bash
git clone https://github.com/DoMaBaem/ai-wildlife-observer.git
cd ai-wildlife-observer
git rev-parse --short HEAD
git ls-files deploy/pi/check_runtime.py
```

현재 브랜치에서 위 검사 파일이 보이지 않으면 `git fetch origin` 후 `git log --all --oneline -- deploy/pi/check_runtime.py`로 도입 커밋을 찾고 `git branch -r --contains <커밋>`으로 사용할 브랜치를 확인한다. 작업 중인 파일이 있으면 별도 worktree를 사용한다. 새 실험은 별도 데이터 폴더를 써서 이전 관측 기록과 구분한다.

## 실행 순서

1. **장치와 환경.** 보드 모델·아키텍처·가용 RAM·디스크, `rpicam-hello --list-cameras`, I²C·SPI·PWM 장치 권한, `systemctl status mosquitto`와 1883·9001·8080·8081 포트 사용 여부를 확인한다. 현재 동작 중인 앱과 센서를 동시에 점유하지 않는다. 설치가 필요하면 저장소 루트에서 `bash deploy/pi/setup.sh`를 실행한다. 핀과 오버레이는 설치 안내와 실제 배선을 대조하고 기존 설정에 필요한 변경만 적용한다.
2. **센서·영상부터 확인.** `.venv/bin/python -m observer --pi --data-dir observer-data/site-session`으로 보정 파일 없이 시작한다. 노트북에서 `http://<파이-IP>:8080/`를 열고 실제 카메라 영상을 보면서 손을 움직여 최신 프레임인지 확인한다. 온습도와 상대 밝기가 갱신되는지, 밝기를 바꾸면 카드와 그래프가 반응하는지 본다. 차트·관측 목록의 날짜 기준은 한국 시간이다.
3. **실제 Qwen 함수 호출.** 추적 앱을 유지한 채 Qwen 기동 전 `curl -fsS http://127.0.0.1:8080/api/performance` 결과를 저장한다. 다른 터미널에서 `bash deploy/pi/run-qwen.sh`를 실행한다. `curl -fsS http://127.0.0.1:8081/health`가 성공하면 저장소 루트에서 아래 검사를 실행한다. Qwen 요청이 실패하면 서버 로그, 모델 파일, 시스템 프롬프트, 실제 반환한 함수·인자 및 메모리부터 점검한다.

```bash
mkdir -p observer-data/site-session/checks
.venv/bin/python deploy/pi/check_runtime.py > observer-data/site-session/checks/runtime.json
cat observer-data/site-session/checks/runtime.json
```

4. **모터 보정.** 관측 앱을 종료하고 실제 장착 상태의 기존 보정 파일을 확인한다. 기존 측정값이 없으면 사용자가 기구를 보는 상태에서 설치 안내에 따라 한 축씩 움직인다. 좌우는 GPIO13, 상하는 GPIO18이다. 축별 양 끝·중앙의 펄스 폭, 방향, 복귀 여부를 기록하고 `--calibration <실측 JSON 경로>`를 추가해 같은 데이터 폴더로 앱을 재시작한다. 보정 파일을 지정해 앱을 시작할 때에도 축이 원위치로 이동한다.
5. **고양이 시연.** `.venv/bin/python -m scripts.prepare_cat_demo`로 모델이 집고양이로 검출하는 인쇄용 사진을 준비하거나 최신 성공한 Actions 실행의 `domestic-cat-print` 파일을 사용한다. 인쇄물을 실제 카메라 앞에서 움직여 아래 항목을 시험한다.

## 합격 기준과 관찰 증거

| 시험 | 현장에서 확인할 결과 |
| --- | --- |
| 실제 웹과 MQTT | 노트북이 Flask 대시보드를 열고 Mosquitto WebSocket 9001로 구독한다. 본체 버튼과 웹에서 각각 추적을 바꾸면 반대편 화면과 LED가 같은 상태를 표시한다. OFF면 LED가 켜진다. |
| 일반 출현과 선택 추적 | OFF에서도 원본 영상과 출현 기록이 갱신된다. ON에서 관심종만 서보가 따라가며 두 개체가 보여도 기존 대상이 유지된다. 출현 이벤트와 자동 추적 상세의 연결을 SQLite에서 확인한다. |
| 가림과 복귀 | 잠깐 가렸다가 같은 위치에 다시 보이면 추적을 재개한다. 완전히 치우면 잠시 재탐색하고 측정한 정면·수평 위치로 복귀한다. 새 ID를 받은 경우와 다른 개체가 남은 경우도 구분해 기록한다. |
| 조건부 알림 | 새로운 실측 데이터 폴더에서 고양이를 보여주기 전에 “오늘 고양이가 나왔으면 다음에 나타날 때 알려줘”를 보낸다. 조회 결과 0건이면 설정이 생기지 않아야 한다. 실제 첫 출현을 기록한 뒤 같은 요청을 보내면 조회 다음에 알림 설정이 실행돼야 한다. 새로운 출현이 기록될 때 브라우저 알림이 한 번 뜨는지 확인한다. |
| 자연어 추적 | “고양이 추적을 켜 줘”로 실제 Qwen이 선택한 함수·종·활성값을 HTTP 응답에서 확인한다. 자동 추적 상태가 변경되고 서보 각도는 화면 오차에 따라 제어 코드가 산출하는지 확인한다. |
| 센서 그래프·조회 | 대시보드에서 실시간과 일·주·월을 전환하고, 짧게 네트워크를 끊었다 복구해 최근 20개 시점이 채워지는지 본다. 날짜·종별 출현 횟수, 최근 관측 시각, 사진 열기도 점검한다. |
| 파이 2GB 동시 실행 | Qwen 기동 전, 로드 후 대기, 요청 처리 중의 가용 RAM·스왑·FPS를 비교한다. 추적이 실제로 움직일 때 제어 지연을 측정한다. 응답 시간과 함수 선택 결과도 기록한다. 메모리가 부족하면 컨텍스트를 2048에서 1024로 줄여 같은 조건으로 재시험한다. |

실험 결과는 사용한 커밋, 보드·카메라·모델, 설정값과 함께 남긴다. PWM 명령 전송 지연과 육안으로 확인한 모터 이동 완료 시간을 구분한다. 움직임이 없어 지연 표본이 0이면 ‘미측정’으로 적는다. 사용자가 필요한 절차를 진행하지 못했으면 그 항목과 마지막으로 확인한 출력을 인계한다.
