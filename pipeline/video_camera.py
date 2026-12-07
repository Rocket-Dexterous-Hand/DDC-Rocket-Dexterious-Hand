"""Estimate an approximate camera track for an uncalibrated walk-through video."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial.transform import Rotation, Slerp


def estimate(run):
    pred = run / "results/scene/preds"
    local = np.load(pred / "local_pcds.npy", mmap_mode="r")
    world = np.load(pred / "registered_pcds.npy", mmap_mode="r")
    confidence = np.load(pred / "registered_confs.npy", mmap_mode="r")
    cap = cv2.VideoCapture(str(run / "input.mp4"))
    count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    if len(world) != (count + 2) // 3:
        raise ValueError("Prediction count does not match every third video frame")
    h, w = confidence.shape[1:]
    y, x = np.indices((h, w))
    pixels = np.stack([x, y], axis=-1).astype("float32")
    center = np.array([(w - 1) / 2, (h - 1) / 2])
    points = local[::4, ::4, ::4]
    with np.errstate(invalid="ignore", divide="ignore"):
        rays = points[..., :2] / points[..., 2:]
        focals = ((pixels[::4, ::4] - center) * rays).sum(-1) / (rays**2).sum(-1)
    focal = np.median(focals[np.isfinite(focals) & (focals > 0)])
    K = np.array([[focal, 0, center[0]], [0, focal, center[1]], [0, 0, 1]])
    ids, rotations, centers = [], [], []
    for i, (xyz, conf) in enumerate(zip(world, confidence)):
        mask = (conf >= np.percentile(conf, 65)) & np.isfinite(xyz).all(-1)
        if mask.sum() < 400:
            continue
        ok, r, t, inliers = cv2.solvePnPRansac(
            xyz[mask][::4], pixels[mask][::4], K, None,
            reprojectionError=3, flags=cv2.SOLVEPNP_EPNP)
        if ok and len(inliers) >= 100:
            rotation = cv2.Rodrigues(r)[0].T
            rotations.append(rotation)
            centers.append((-rotation @ t).ravel())
            ids.append(i * 3)
    if len(ids) < 6:
        raise ValueError("Too few reliable poses for an uncalibrated video")
    rotations = np.array(rotations)
    up = -np.median(rotations[:, :, 1], axis=0)
    up /= np.linalg.norm(up)
    right = rotations[0, :, 0].copy()
    right -= up * (right @ up)
    right /= np.linalg.norm(right)
    basis = np.stack([right, np.cross(up, right), up])
    sample = world[::4, ::4, ::4]
    mask = np.isfinite(sample).all(-1) & (confidence[::4, ::4, ::4] > 6)
    floor = np.quantile(sample[mask] @ up, .025)
    height_above_floor = np.median(np.array(centers) @ up) - floor
    if height_above_floor <= 0:
        raise ValueError("Could not estimate floor below camera")
    scale = 1.6 / height_above_floor
    positions = np.array(centers) @ basis.T * scale
    positions[:, 2] -= floor * scale
    frames = np.arange(count)
    track = np.tile(np.eye(4), (count, 1, 1))
    track[:, :3, :3] = Slerp(ids, Rotation.from_matrix(basis @ rotations))(
        frames.clip(ids[0], ids[-1])).as_matrix()
    track[:, :3, 3] = np.column_stack([np.interp(frames, ids, col) for col in positions.T])
    resize = round(224 * max(width, height) / min(width, height)) / max(width, height)
    calibration = [[focal * width / round(width * resize), 0, (width-1)/2],
                   [0, focal * height / round(height * resize), (height-1)/2], [0, 0, 1]]
    return dict(width=width, height=height, K=calibration, assumed_camera_height_m=1.6,
                pose_source="SLAM3R PnP", solved_frames=len(ids),
                frames=[dict(frame=i, camera_to_world=t.tolist()) for i, t in enumerate(track)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    run = parser.parse_args().run
    track = estimate(run)
    temp = run / "camera.tmp.json"
    temp.write_text(json.dumps(track))
    temp.replace(run / "camera.json")
