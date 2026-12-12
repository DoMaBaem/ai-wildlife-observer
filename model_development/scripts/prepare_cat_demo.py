"""Find a real ENA24 cat photo the deployed detector tracks, and save it for printing."""

import argparse
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

import cv2
import numpy as np

from observer.vision import DEFAULT_MODEL_DIR, WildlifeDetector


DATASET = "https://lila.science/datasets/ena24detection/"
LICENSE = "https://cdla.dev/permissive-1-0/"
IMAGE_BASE = "https://storage.googleapis.com/public-datasets-lila/ena24/images/"
# ENA24's published annotations assign category 19 (Domestic Cat) to these photos.
PHOTO_IDS = (6690, 6743, 6870, 6879, 6684, 6687, 6871)


def check_tracking(detector, frame):
    height, width = frame.shape[:2]
    shift = max(1, round(width * 0.02))
    moved = cv2.warpAffine(frame, np.float32([[1, 0, shift], [0, 1, 0]]), (width, height),
                           borderMode=cv2.BORDER_CONSTANT)
    _, first = detector.detect(frame)
    _, second = detector.detect(moved)
    for initial in first:
        if initial.species != "Domestic Cat":
            continue
        for subsequent in second:
            if (subsequent.species == initial.species and subsequent.track_id == initial.track_id
                    and subsequent.center[0] > initial.center[0]):
                return initial, subsequent
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("observer-data/demo-photo"))
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL_DIR)
    args = parser.parse_args()
    for photo_id in PHOTO_IDS:
        url = f"{IMAGE_BASE}{photo_id}.jpg"
        with urlopen(url, timeout=30) as response:
            raw = response.read()
        frame = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError(f"Unable to decode ENA24 photograph {photo_id}")
        # Each photograph represents a fresh camera sequence with its own tracking IDs.
        result = check_tracking(WildlifeDetector(args.model), frame)
        if result is None:
            print(f"ENA24 {photo_id}: no matching Domestic Cat track across both frames", flush=True)
            continue
        initial, subsequent = result
        args.output.mkdir(parents=True, exist_ok=True)
        photo = args.output / f"ena24-{photo_id}.jpg"
        photo.write_bytes(raw)
        digest = sha256(raw).hexdigest()
        source = (
            f"Print the original photograph {photo.name} for the camera tracking demonstration.\n"
            f"Source (original JPEG, unmodified): {url}\nDataset: {DATASET}\n"
            f"Data license: Community Data License Agreement – Permissive 1.0 ({LICENSE})\n"
            "Citation: H. Yousif, R. Kays, Z. He (2019). Dynamic Programming Selection of Object "
            "Proposals for Sequence-Level Animal Species Classification in the Wild. "
            "IEEE Transactions on Circuits and Systems for Video Technology.\n"
            f"SHA-256: {digest}\n"
            f"Detector: Domestic Cat, track {initial.track_id}, "
            f"confidence {initial.confidence:.3f} / {subsequent.confidence:.3f} "
            "(original / shifted input).\n"
        )
        photo.with_suffix(".txt").write_text(source, encoding="utf-8")
        print(source, flush=True)
        return
    raise RuntimeError("The deployed model did not track a Domestic Cat in the selected ENA24 photos.")


if __name__ == "__main__":
    main()
