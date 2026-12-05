# Raspberry Pi Camera V1용 베어링형 팬·틸트

[inertiarobotics의 Pan-Tilt-Camera-B](https://github.com/inertiarobotics/Pan-Tilt-Camera-B)를 바탕으로 OV5647 카메라 고정판을 V1 기판에 맞추고, 하부 팬 받침대와 카메라 고정판의 일자 서보혼 홈을 넓힌 버전이다. 기판 치수는 [Raspberry Pi Spy의 카메라 모듈 도면](https://www.raspberrypi-spy.co.uk/2013/05/pi-camera-module-mechanical-dimensions/)을 참고했다. 원 설계의 저작권 및 MIT 라이선스는 [LICENSE_original.txt](LICENSE_original.txt)에 수록했다.

| STL 파일 | 용도 |
| --- | --- |
| [00_check_your_horn.stl](STL/00_check_your_horn.stl) | 서보혼 끼움 확인용 시험편. 조립에 포함되지 않는다. |
| [01_bearing_pan_horn_pocket.stl](STL/01_bearing_pan_horn_pocket.stl) | 하부 팬 받침대. 베어링 자리 4개와 좌우 회전용 서보혼 홈이 있다. |
| [02_v1_camera_horn_pocket.stl](STL/02_v1_camera_horn_pocket.stl) | V1 카메라 고정판. 측면 서보혼과 결합해 카메라를 위아래로 기울인다. |
| [03_existing_tilt_frame.stl](STL/03_existing_tilt_frame.stl) | 기존 틸트 프레임. 이미 출력했다면 재사용할 수 있다. |

STL 단위는 mm이며 출력 배율은 100%다. 홈의 설계 치수는 길이 34.4 mm, 팔 폭 6.2 mm, 중심부 지름 8.8 mm다. 실제 서보혼과 출력물의 끼움은 시험편으로 먼저 확인한다. 베어링 자리와 실제 베어링의 끼워맞춤도 별도로 확인한다.
