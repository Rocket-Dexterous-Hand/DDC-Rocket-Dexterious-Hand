"""Create a replay sequence from MoGe-2 pseudo-depth. No flight hardware I/O."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", default="Ruicheng/moge-2-vits-normal")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--frames", type=int, default=16)
    parser.add_argument("--fov-x", type=float)
    parser.add_argument("--level", type=int, default=1)
    args = parser.parse_args()
    if args.frames < 2 or not 0 <= args.level <= 9 or (args.fov_x is not None and not 0 < args.fov_x < 180):
        parser.error("invalid frame count, resolution level or field of view")

    import torch
    from moge.model.v2 import MoGeModel

    if args.device == "cpu":
        torch.set_num_threads(4)
    model = MoGeModel.from_pretrained(args.model).to(args.device).eval()
    cap = cv2.VideoCapture(str(args.video))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {args.video}")
    try:
        args.output.mkdir(parents=True, exist_ok=False)
        frames, calibration = [], []
        fps = cap.get(cv2.CAP_PROP_FPS)
        for index in range(args.frames):
            ok, bgr = cap.read()
            if not ok:
                if index < int(cap.get(cv2.CAP_PROP_FRAME_COUNT)):
                    raise RuntimeError(f"Failed to decode frame {index}")
                break
            height, width = bgr.shape[:2]
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            tensor = torch.from_numpy(rgb).to(device=args.device, dtype=torch.float32)
            tensor = tensor.permute(2, 0, 1) / 255
            with torch.inference_mode():
                pred = model.infer(tensor, resolution_level=args.level, fov_x=args.fov_x)
            depth = pred["depth"].detach().cpu().numpy().astype(np.float32, copy=True)
            mask = pred["mask"].detach().cpu().numpy().astype(bool)
            depth[~mask | ~np.isfinite(depth) | (depth <= 0)] = np.nan
            normalized = pred["intrinsics"].detach().cpu().numpy()
            calibration.append(np.diag([width, height, 1]) @ normalized)
            image_name, depth_name = f"{index:05d}.png", f"{index:05d}.npy"
            if not cv2.imwrite(str(args.output / image_name), bgr):
                raise RuntimeError("Unable to save RGB frame")
            np.save(args.output / depth_name, depth, allow_pickle=False)
            frames.append({"timestamp_s": cap.get(cv2.CAP_PROP_POS_MSEC) / 1000,
                           "image": image_name, "depth": depth_name})
            print(f"{index+1}: valid depth {np.isfinite(depth).mean():.1%}", flush=True)
        if len(frames) < 2:
            raise RuntimeError("At least two decoded frames are needed")
        timestamp_source = "OpenCV decoder position"
        times = [frame["timestamp_s"] for frame in frames]
        if not np.isfinite(times).all() or np.any(np.diff(times) <= 0):
            if not np.isfinite(fps) or fps <= 0:
                raise RuntimeError("No usable video timebase")
            for index, frame in enumerate(frames):
                frame["timestamp_s"] = index / fps
            timestamp_source = "nominal FPS, offline positioning only"
        metadata = {"depth_source": "moge2_predicted", "model": args.model,
                    "timestamp_source": timestamp_source, "intrinsics_source": "median MoGe estimates",
                    "intrinsics_px": np.median(calibration, axis=0).tolist(), "frames": frames}
        (args.output / "sequence.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    finally:
        cap.release()


if __name__ == "__main__":
    main()
