import argparse
from dataclasses import asdict
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .pwm import Axis, CHANNEL, PERIOD_NS, PWMChannel, find_pwm_chip


def save_axis(path, name, axis):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data[name] = asdict(axis)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        json.dump(data, output, ensure_ascii=False, indent=2)
        output.write("\n")
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Measure one pan/tilt axis by stepping its servo pulse")
    parser.add_argument("axis", choices=CHANNEL)
    parser.add_argument("--start-us", type=int, required=True)
    parser.add_argument("--min-us", type=int, required=True)
    parser.add_argument("--max-us", type=int, required=True)
    parser.add_argument("--step-us", type=int, default=10)
    parser.add_argument("--pwm-chip")
    parser.add_argument("--output", type=Path, default=Path("observer-data/calibration.json"))
    args = parser.parse_args()
    if not 0 < args.min_us <= args.start_us <= args.max_us < PERIOD_NS / 1000 or args.step_us <= 0:
        parser.error("Check the start pulse, allowed pulse range and step.")
    sides = ("왼쪽", "오른쪽") if args.axis == "pan" else ("위", "아래")
    print(f"-/+로 펄스를 조정하고, {sides[0]} 한계에서 n, 정면·수평에서 h, {sides[1]} 한계에서 p를 입력하세요.")
    print("복귀 위치를 기록한 뒤 r을 누르면 그 위치로 이동합니다. 양쪽에서 복귀를 확인하세요.")
    print("s는 측정값 저장, q는 저장하지 않고 종료합니다. 각 명령 뒤 Enter를 누르세요.")
    output = PWMChannel(find_pwm_chip(args.pwm_chip), CHANNEL[args.axis])
    pulse = args.start_us
    marks = {}
    try:
        output.pulse(pulse)
        while True:
            action = input(f"{pulse} µs > ").strip().lower()
            if action == "q":
                return
            if action in ("+", "-"):
                candidate = pulse + (args.step_us if action == "+" else -args.step_us)
                if args.min_us <= candidate <= args.max_us:
                    output.pulse(candidate)
                    pulse = candidate
                else:
                    print("지정한 펄스 한계입니다.")
            elif action in ("n", "h", "p"):
                marks[action] = pulse
                print(f"기록 {action} = {pulse} µs")
            elif action == "r":
                if "h" not in marks:
                    print("복귀 위치에서 h를 눌러 먼저 기록하세요.")
                    continue
                pulse = marks["h"]
                output.pulse(pulse)
            elif action == "s":
                if set(marks) != {"n", "h", "p"}:
                    print("두 한계와 복귀 위치를 먼저 기록하세요.")
                    continue
                try:
                    low = float(input(f"중앙에서 {sides[0]} 한계까지 실측 각도(양수 °) > "))
                    high = float(input(f"중앙에서 {sides[1]} 한계까지 실측 각도(양수 °) > "))
                    axis = Axis(-low, high, marks["n"], marks["h"], marks["p"])
                except ValueError as error:
                    print(error)
                    continue
                save_axis(args.output, args.axis, axis)
                print(f"{args.axis} 측정값을 {args.output}에 저장했습니다.")
                return
    finally:
        output.close()


if __name__ == "__main__":
    main()
