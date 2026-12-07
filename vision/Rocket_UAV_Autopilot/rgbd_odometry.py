"""Offline sparse RGB-D visual odometry in the first camera's optical frame."""
import argparse
import csv
from pathlib import Path

import cv2
import numpy as np


def estimate(old_px, new_px, depth, intrinsics, *, motion_gate=None, diagnostics=None,
             solver='epnp'):
    height, width = depth.shape
    pixel = np.rint(old_px)
    inside = ((pixel[:, 0] >= 0) & (pixel[:, 0] < width)
              & (pixel[:, 1] >= 0) & (pixel[:, 1] < height)
              & np.isfinite(new_px).all(axis=1))
    old_px, new_px, pixel = old_px[inside], new_px[inside], pixel[inside].astype(int)
    z = depth[pixel[:, 1], pixel[:, 0]]
    valid = np.isfinite(z) & (z > 0.15) & (z < 12.0)
    old_px, new_px, z = old_px[valid], new_px[valid], z[valid]
    count = len(z)
    if count < 12:
        return None, count, 0, None
    rays = np.column_stack((old_px, np.ones(count))) @ np.linalg.inv(intrinsics).T
    xyz = np.ascontiguousarray(rays * z[:, None])
    image = np.ascontiguousarray(new_px, dtype=np.float64)
    if solver == 'magsac':
        params = cv2.UsacParams()
        params.score = cv2.SCORE_METHOD_MAGSAC
        params.threshold = 2.0
        params.confidence = .99
        params.maxIterations = 100
        ok, _, rvec, tvec, inliers = cv2.solvePnPRansac(
            xyz, image, intrinsics.copy(), None, params=params)
    elif solver == 'epnp':
        ok, rvec, tvec, inliers = cv2.solvePnPRansac(
            xyz, image, intrinsics, None, iterationsCount=100,
            reprojectionError=2.0, confidence=0.99, flags=cv2.SOLVEPNP_EPNP)
    else:
        raise ValueError(f'Unknown PnP solver: {solver}')
    n = len(inliers) if inliers is not None else 0
    if not ok or n < 12 or n / count < 0.5:
        return None, count, n, None
    keep = inliers.ravel()
    if np.min(np.ptp(image[keep], axis=0) / [width, height]) < 0.12:
        return None, count, n, None
    rvec, tvec = cv2.solvePnPRefineLM(xyz[keep], image[keep], intrinsics, None, rvec, tvec)
    rotation = cv2.Rodrigues(rvec)[0]
    if np.mean((xyz[keep] @ rotation.T + tvec.ravel())[:, 2] > 0) < 0.95:
        return None, count, n, None
    projected = cv2.projectPoints(xyz[keep], rvec, tvec, intrinsics, None)[0].reshape(-1, 2)
    error = float(np.median(np.linalg.norm(projected - image[keep], axis=1)))
    if not np.isfinite(error) or error > 2.0:
        return None, count, n, error
    transform = np.eye(4)
    transform[:3, :3] = rotation
    transform[:3, 3] = tvec.ravel()
    if motion_gate is not None:
        reason = motion_gate(xyz, image, intrinsics, transform)
        if diagnostics is not None and reason:
            diagnostics["rejection"] = reason
        if reason:
            return None, count, n, error
    return transform, count, n, error


def track(previous, current, *, depth=None):
    empty = np.empty((0, 2), dtype=np.float32)
    mask = None
    if depth is not None:
        mask = np.asarray(np.isfinite(depth) & (depth > .15) & (depth < 12.), dtype=np.uint8)
        # Avoid placing features directly on the boundary of a missing-depth region.
        mask = cv2.erode(mask, np.ones((3, 3), dtype=np.uint8))
    points = cv2.goodFeaturesToTrack(previous, 150, 0.015, 8, mask=mask)
    if points is None:
        return empty, empty
    moved, status, _ = cv2.calcOpticalFlowPyrLK(previous, current, points, None)
    if moved is None or not status.any():
        return empty, empty
    valid = status.ravel().astype(bool)
    old, new = points[valid], moved[valid]
    back, status, _ = cv2.calcOpticalFlowPyrLK(current, previous, new, None)
    if back is None:
        return empty, empty
    accepted = status.ravel().astype(bool) & (np.linalg.norm((back-old).reshape(-1, 2), axis=1) < 1)
    return old.reshape(-1, 2)[accepted], new.reshape(-1, 2)[accepted]


def replay(directory, output, motion_gate=None, *, threads=4, solver='epnp', depth_features=False):
    import json
    info = json.loads((directory / "sequence.json").read_text(encoding="utf-8"))
    intrinsics = np.asarray(info["intrinsics_px"], dtype=np.float64)
    if intrinsics.shape != (3, 3) or not np.isfinite(intrinsics).all() or min(intrinsics[0,0], intrinsics[1,1]) <= 0:
        raise ValueError("Invalid camera intrinsics")
    previous = None
    world_from_camera = np.eye(4)
    segment = 0
    valid_count = 0
    last_time = -np.inf
    cv2.setNumThreads(threads)
    with output.open("x", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["timestamp_s", "depth_source", "segment", "pose_valid", "tracks",
                         "depth_matches", "inliers", "median_reprojection_px", "rejection",
                         "x_m", "y_m", "z_m", "rx_rad", "ry_rad", "rz_rad"])
        for sample in info["frames"]:
            timestamp = float(sample["timestamp_s"])
            if not np.isfinite(timestamp) or timestamp <= last_time:
                raise ValueError("Frame timestamps must increase strictly")
            last_time = timestamp
            gray = cv2.imread(str(directory / sample["image"]), cv2.IMREAD_GRAYSCALE)
            depth = np.load(directory / sample["depth"], allow_pickle=False)
            if gray is None or gray.shape != depth.shape:
                raise ValueError("Expected registered RGB and axial depth on the same pixel grid")
            old, new = (track(previous[0], gray, depth=previous[1] if depth_features else None)
                        if previous is not None else (np.empty((0, 2)), np.empty((0, 2))))
            diagnostics = {}
            relative, count, inliers, error = (estimate(old, new, previous[1], intrinsics, motion_gate=motion_gate,
                                                       diagnostics=diagnostics, solver=solver)
                                              if previous is not None else (None, 0, 0, None))
            if relative is not None:
                world_from_camera = world_from_camera @ np.linalg.inv(relative)
                valid_count += 1
                pose = [*world_from_camera[:3, 3], *cv2.Rodrigues(world_from_camera[:3, :3])[0].ravel()]
            else:
                segment += 1
                world_from_camera = np.eye(4)
                pose = [""] * 6
            writer.writerow([timestamp, info["depth_source"], segment, int(relative is not None),
                             len(old) if previous is not None else 0, count, inliers, error,
                             diagnostics.get("rejection", "" if relative is not None else "initial_or_geometry"), *pose])
            previous = gray, depth
    print(f"{info['depth_source']}: {valid_count}/{max(len(info['frames'])-1, 0)} estimated transitions")


def self_test():
    rng = np.random.default_rng(8)
    k = np.array([[420.,0,320],[0,420,240],[0,0,1]])
    pixels = np.float64([(x,y) for y in range(40,440,45) for x in range(45,600,50)])
    depth = np.full((480,640), np.nan, dtype=np.float32)
    z = rng.uniform(2,5,len(pixels)).astype(np.float32)
    depth[pixels[:,1].astype(int),pixels[:,0].astype(int)] = z
    xyz = (np.column_stack((pixels,np.ones(len(z)))) @ np.linalg.inv(k).T) * z[:,None]
    r = np.array([0.015,-0.035,0.01])
    t = np.array([-0.12,0.025,0.03])
    observed = cv2.projectPoints(xyz,r,t,k,None)[0].reshape(-1,2)
    observed[::8] += 30
    transform, _, inliers, error = estimate(pixels, observed, depth, k)
    if transform is None:
        raise AssertionError("Known motion rejected")
    translation_error = np.linalg.norm(transform[:3,3]-t)
    rotation_error = np.linalg.norm(cv2.Rodrigues(transform[:3,:3])[0].ravel()-r)
    assert translation_error < 0.002 and rotation_error < 0.002
    assert estimate(pixels, observed, np.full_like(depth,np.nan), k)[0] is None
    assert estimate(pixels[:8], observed[:8], depth, k)[0] is None
    invalid = np.full_like(observed, np.nan)
    assert estimate(pixels, invalid, depth, k)[0] is None
    magsac, _, _, _ = estimate(pixels, observed, depth, k, solver='magsac')
    assert magsac is not None and np.linalg.norm(magsac[:3, 3] - t) < .002
    image = rng.integers(0, 256, (96, 128), dtype=np.uint8)
    coverage = np.full(image.shape, np.nan, dtype=np.float32)
    coverage[:, 64:] = 2.
    selected, _ = track(image, image.copy(), depth=coverage)
    assert len(selected) >= 12 and np.all(selected[:, 0] >= 65)
    assert not len(track(image, image, depth=np.full_like(coverage, np.nan))[0])
    print(f"PASS: {inliers} inliers, translation error {translation_error:.6f} m, rotation error {rotation_error:.6f} rad, reprojection {error:.4f} px")
    print("PASS: rejects missing depth and insufficient correspondences")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--sequence", type=Path)
    parser.add_argument("--output", type=Path, default=Path("poses.csv"))
    parser.add_argument('--motion-gate', action='store_true')
    parser.add_argument('--threads', type=int, choices=(1, 2, 4), default=4)
    parser.add_argument('--solver', choices=('epnp', 'magsac'), default='epnp')
    parser.add_argument('--depth-features', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        self_test()
    elif args.sequence:
        if args.motion_gate:
            from motion_gate import check_motion_support
        else:
            check_motion_support = None
        replay(args.sequence, args.output, check_motion_support, threads=args.threads,
               solver=args.solver, depth_features=args.depth_features)
    else:
        parser.error("provide --self-test or --sequence")

