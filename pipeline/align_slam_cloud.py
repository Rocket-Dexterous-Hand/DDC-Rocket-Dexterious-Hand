"""Align SLAM3R points to metric Z-up using this synthetic video's camera track."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np


def align_cameras(extrinsics, reference):
    rotations = extrinsics[:, :3, :3]
    centers = -np.einsum("nji,nj->ni", rotations, extrinsics[:, :3, 3])
    truth = reference[:, :3, 3]
    centered = centers - centers.mean(axis=0)
    centered_truth = truth - truth.mean(axis=0)
    if np.linalg.matrix_rank(centered) < 2 or np.linalg.matrix_rank(centered_truth) < 2:
        raise ValueError("Camera trajectories need at least two independent directions")
    u, singular, vt = np.linalg.svd(centered_truth.T @ centered)
    handedness = np.ones(3)
    handedness[-1] = np.sign(np.linalg.det(u @ vt))
    rotation = (u * handedness) @ vt
    scale = np.sum(singular * handedness) / np.sum(centered ** 2)
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("Invalid camera alignment scale")
    offset = truth.mean(axis=0) - scale * (rotation @ centers.mean(axis=0))
    errors = np.linalg.norm(scale * centers @ rotation.T + offset - truth, axis=1)
    pred_forward = np.einsum("ij,nj->ni", rotation, rotations[:, 2, :])
    forward_agreement = np.clip(np.sum(pred_forward * reference[:, :3, 2], axis=1), -1, 1)
    angle = np.degrees(np.arccos(forward_agreement))
    return scale, rotation, offset, {
        "camera_center_rmse_m": float(np.sqrt(np.mean(errors ** 2))),
        "camera_forward_median_error_deg": float(np.median(angle)),
    }


def write_cloud(path, xyz, rgb):
    vertices = np.empty(len(xyz), dtype=[(name, "<f4") for name in ("x", "y", "z")] +
                        [(name, "u1") for name in ("red", "green", "blue")])
    for column, name in enumerate(vertices.dtype.names[:3]):
        vertices[name] = xyz[:, column]
    for column, name in enumerate(vertices.dtype.names[3:]):
        vertices[name] = rgb[:, column]
    with path.open("wb") as stream:
        stream.write(("ply\nformat binary_little_endian 1.0\n" +
                      f"element vertex {len(xyz)}\nproperty float x\nproperty float y\n" +
                      "property float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n").encode())
        vertices.tofile(stream)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("cameras", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--frame-step", type=int, default=3)
    parser.add_argument("--confidence", type=float, default=12)
    args = parser.parse_args()
    config = json.loads(args.cameras.read_text())
    directory = args.predictions
    world = np.load(directory / "registered_pcds.npy")
    confidence = np.load(directory / "registered_confs.npy")
    color = np.load(directory / "input_imgs.npy")
    if world.shape != color.shape or confidence.shape != world.shape[:-1]:
        raise ValueError((world.shape, confidence.shape, color.shape))
    count, height, width, _ = world.shape
    original_w, original_h = config["width"], config["height"]
    short = min(original_w, original_h)
    long = max(original_w, original_h)
    resize = round(224 * long / short) / long
    resized_w, resized_h = round(original_w * resize), round(original_h * resize)
    calibration = np.diag([resized_w / original_w, resized_h / original_h, 1.0]) @ np.array(config["K"])
    calibration[0, 2] -= resized_w // 2 - width // 2
    calibration[1, 2] -= resized_h // 2 - height // 2
    v, u = np.indices((height, width))
    pixels = np.stack((u, v), axis=-1).astype(np.float32)
    references = {f["frame"]: f["camera_to_world"] for f in config["frames"]}
    predicted, reference, inlier_counts = [], [], []
    rng = np.random.default_rng(42)
    cv2.setRNGSeed(42)
    for index, (xyz, conf) in enumerate(zip(world, confidence)):
        good = (conf >= max(args.confidence, np.percentile(conf, 50))) & np.isfinite(xyz).all(axis=-1)
        object_pts = xyz[good].astype(np.float32)
        image_pts = pixels[good]
        if len(object_pts) < 20:
            continue
        selection = rng.choice(len(object_pts), min(5000, len(object_pts)), replace=False)
        ok, rvec, tvec, inliers = cv2.solvePnPRansac(
            object_pts[selection], image_pts[selection], calibration, None,
            iterationsCount=300, reprojectionError=4.0, flags=cv2.SOLVEPNP_EPNP
        )
        if not ok or len(inliers) < 100:
            continue
        predicted.append(np.column_stack((cv2.Rodrigues(rvec)[0], tvec)))
        reference.append(references[index * args.frame_step])
        inlier_counts.append(len(inliers))
    if len(predicted) < 6:
        raise RuntimeError(f"Only {len(predicted)} frames aligned")
    reference = np.array(reference)
    scale, rotation, offset, report = align_cameras(np.array(predicted), reference)
    mask = (confidence >= args.confidence) & np.isfinite(world).all(axis=-1)
    xyz = scale * world[mask] @ rotation.T + offset
    rgb = color[mask].clip(0, 255).astype(np.uint8)
    scores = confidence[mask]
    bounds = np.quantile(xyz, [0.003, .997], axis=0)
    keep = np.all((xyz >= bounds[0]) & (xyz <= bounds[1]), axis=1)
    xyz, rgb, scores = xyz[keep], rgb[keep], scores[keep]
    order = np.argsort(-scores)
    _, unique_rows = np.unique(np.floor(xyz[order] / .017).astype(np.int64), axis=0, return_index=True)
    keep = order[unique_rows]
    write_cloud(args.output, xyz[keep], rgb[keep])
    report.update(source="SLAM3R", frames=count, frames_used_for_alignment=len(predicted),
                  median_pnp_inliers=int(np.median(inlier_counts)), point_count=len(keep),
                  scale=float(scale), rotation=rotation.tolist(), offset=offset.tolist(),
                  output_bounds=np.array([xyz[keep].min(axis=0), xyz[keep].max(axis=0)]).tolist())
    args.output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
