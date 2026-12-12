import argparse
from json import dumps
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory


def make_example_portable(export_dir: Path) -> None:
    example = export_dir / "model_ncnn.py"
    if not example.is_file():
        return
    source = example.read_text(encoding="utf-8")
    updated = source
    for name in ("model.ncnn.param", "model.ncnn.bin"):
        absolute = dumps(str((export_dir / name).resolve()), ensure_ascii=False)
        updated = updated.replace(absolute, f"str(Path(__file__).resolve().with_name({name!r}))")
    if updated != source:
        example.write_text("from pathlib import Path\n\n" + updated, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export a trained Ultralytics checkpoint to NCNN and verify it."
    )
    parser.add_argument("weights", type=Path, help="Fine-tuned PyTorch .pt file.")
    parser.add_argument("--imgsz", type=int, default=640, help="Square input size.")
    parser.add_argument("--output-dir", type=Path, help="Destination for the exported model.")
    args = parser.parse_args()

    weights = args.weights.resolve()
    if not weights.is_file() or weights.suffix.lower() != ".pt":
        parser.error(f"Expected an existing .pt file: {weights}")
    if args.imgsz <= 0:
        parser.error("--imgsz must be positive")

    output = (args.output_dir or weights.with_name(f"{weights.stem}_ncnn_model")).resolve()
    if output.exists():
        parser.error(f"Output already exists: {output}")

    import numpy as np
    from ultralytics import YOLO

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ncnn-export-", dir=output.parent) as temporary:
        staged_weights = Path(temporary, weights.name)
        shutil.copyfile(weights, staged_weights)
        detector = YOLO(str(staged_weights), task="detect")
        expected_names = detector.names
        export_dir = Path(detector.export(format="ncnn", imgsz=args.imgsz, device="cpu"))

        for name in ("model.ncnn.param", "model.ncnn.bin", "metadata.yaml"):
            artifact = export_dir / name
            if not artifact.is_file() or artifact.stat().st_size == 0:
                raise RuntimeError(f"Missing or empty NCNN output file: {name}")

        ncnn_model = YOLO(str(export_dir), task="detect")
        sample = np.zeros((args.imgsz, args.imgsz, 3), dtype=np.uint8)
        result = ncnn_model.predict(source=sample, imgsz=args.imgsz, device="cpu", verbose=False)
        if len(result) != 1 or result[0].names != expected_names:
            raise RuntimeError("NCNN output did not preserve the checkpoint's class mapping.")

        make_example_portable(export_dir)
        export_dir.rename(output)

    print(f"NCNN export verified: {output}")


if __name__ == "__main__":
    main()
