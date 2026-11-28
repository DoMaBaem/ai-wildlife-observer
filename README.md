# AI 기반 생태 관측 시스템 · 동물 검출 모델

한성대학교 **모바일&스마트시스템** 미니프로젝트에서 사용한 동물 검출 모델이다. Raspberry Pi 4(2 GB)에 연결한 일반 카메라 영상에서 YOLO26n이 관심종의 위치를 검출하고, 시스템은 그 위치를 ByteTrack과 팬틸트 제어에 사용한다. 이 저장소에는 학습 노트북, 최종 가중치, 평가 결과, 라즈베리파이 배포용 NCNN 변환 코드가 들어 있다.

## 검출 성능

최종 PyTorch 체크포인트 `models/best.pt`를 입력 크기 640으로 평가했다. 지표는 21개 클래스의 전체 결과이며 값이 클수록 좋다.

| 데이터 | 이미지 | 정답 박스 | Precision | Recall | mAP@0.50 | mAP@0.50:0.95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 검증(VAL) | 885 | 923 | 88.40% | 82.76% | 88.98% | 67.03% |
| 테스트(TEST) | 879 | 933 | 91.99% | 83.85% | 89.91% | 63.76% |

[평가 원본 CSV](evaluation/final_metrics.csv) · [체크포인트 선택 기록](evaluation/selected_candidate.json) · [검증 지표 흐름](evaluation/wildlife_validation_metrics.png) · [학습·검증 손실 곡선](evaluation/wildlife_loss_curves.png)

## 학습 재현

[학습 노트북](training/ENA24_YOLO26n_T4_Final.ipynb)을 Colab에서 열고 GPU 런타임으로 실행한다. 데이터 준비, 분할, 학습, 검증·테스트 평가를 순서대로 실행할 수 있다. 원래 학습 로그와 결과 그래프가 들어 있다.

- [ENA24-detection](https://lila.science/datasets/ena24detection/)의 카메라 트랩 이미지 중 21개 동물 클래스를 사용했다. 같은 촬영 그룹이 여러 분할에 걸치지 않도록 했으며, 목표 분할은 80/10/10이다.
- COCO 사전학습 YOLO26n을 Tesla T4에서 파인튜닝했다. 최대 120 epoch, 조기 종료 patience 18로 설정했고 64 epoch에서 종료했다.
- AdamW, 배치 16, 초기 학습률 0.001, cosine 스케줄러를 사용했다. 전체 설정은 [학습 설정표](evaluation/training_settings.csv)와 [실험 설정](training/experiment_config.json)에 있다.

## NCNN 변환과 이미지 추론

저장소 루트에서 CPU로 변환한다. 변환 코드는 NCNN 파일을 만들고, 샘플 입력으로 한 번 실행해 클래스 매핑을 확인한다.

```bash
python -m pip install -r requirements-export.txt
python scripts/export_ncnn.py models/best.pt
```

내보낸 `models/best_ncnn_model/` 폴더 전체를 Raspberry Pi에 복사한다. 해당 폴더의 `.param`, `.bin`, `metadata.yaml`을 함께 둔다. Raspberry Pi에서 Ultralytics와 NCNN을 설치한 환경에서 아래처럼 이미지 한 장을 테스트할 수 있다.

```bash
yolo predict model=models/best_ncnn_model source=example.jpg imgsz=640 device=cpu
```

[Ultralytics NCNN 내보내기 문서](https://docs.ultralytics.com/integrations/ncnn)
