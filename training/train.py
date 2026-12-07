"""Train the project's four-label YOLOv8 detector with your own dataset."""

import argparse
from pathlib import Path

from ultralytics import YOLO


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True, help="Path to the dataset YAML.")
    parser.add_argument("--weights", default="yolov8n.pt", help="Starting checkpoint.")
    parser.add_argument("--device", default="cpu", help="CPU or a CUDA device index such as 0.")
    parser.add_argument("--epochs", type=int, default=150)
    args = parser.parse_args()
    if not args.data.is_file():
        parser.error(f"Dataset configuration does not exist: {args.data}")

    model = YOLO(args.weights)
    model.train(
        data=str(args.data.resolve()),
        project="runs/detect",
        name="drowsy_v1_safe",
        device=args.device,
        epochs=args.epochs,
        imgsz=640,
        batch=4,
        workers=0,          # Windows
        seed=42,
        patience=30,
        save=True,
        exist_ok=True,

        # nhỏ-đối-tượng, tránh méo nhãn
        rect=True,
        cache='disk',
        mosaic=0.05,
        close_mosaic=20,
        mixup=0.0,
        erasing=0.3,
        degrees=6, translate=0.04, scale=0.15,
        fliplr=0.5,
        hsv_h=0.015, hsv_s=0.5, hsv_v=0.3,

        # tối ưu
        optimizer="AdamW",
        lr0=0.003, lrf=0.1, cos_lr=True,
        weight_decay=0.0005,
        warmup_epochs=5,
        deterministic=True,

        # loss nhấn bbox nhỏ
        box=8.0, cls=0.5, dfl=1.5
    )


if __name__ == "__main__":
    main()
