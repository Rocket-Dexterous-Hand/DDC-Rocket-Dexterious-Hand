"""Controlled depth ablation with identical noisy 2D correspondences per trial."""
import csv
from pathlib import Path
import sys

import cv2
import numpy as np

from rgbd_odometry import estimate


def angle(a, b):
    return float(np.degrees(np.arccos(np.clip(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)), -1, 1))))


def main(output):
    cv2.setNumThreads(4)
    k = np.array([[420., 0, 320], [0, 420, 240], [0, 0, 1]])
    pixels = np.float64([(x, y) for y in range(60, 441, 38) for x in range(65, 596, 38)])
    x, y = pixels.astype(int).T
    rows = []
    for trial in range(60):
        rng = np.random.default_rng(2026 + trial)
        z = rng.uniform(1.5, 5.0, len(pixels))
        points = (np.column_stack((pixels, np.ones(len(z)))) @ np.linalg.inv(k).T) * z[:, None]
        truth = rng.normal(size=3)
        truth *= rng.uniform(.08, .18) / np.linalg.norm(truth)
        rotation = rng.uniform(-.04, .04, 3)
        projected = cv2.projectPoints(points, rotation, truth, k, None)[0].reshape(-1, 2)
        projected += rng.normal(0, .35, projected.shape)
        corrupted = rng.choice(len(z), len(z)//10, replace=False)
        projected[corrupted] += rng.uniform(18, 45, (len(corrupted), 2))
        essential, mask = cv2.findEssentialMat(pixels, projected, k, method=cv2.RANSAC,
                                               prob=.999, threshold=1.0)
        if essential is not None and essential.shape == (3, 3):
            count, _, direction, _ = cv2.recoverPose(essential, pixels, projected, k, mask=mask)
            rows.append(("RGB only", trial, int(count >= 12), "", "",
                         angle(direction.ravel(), truth) if count >= 12 else "", ""))
        else:
            rows.append(("RGB only", trial, 0, "", "", "", ""))

        noisy = z + rng.normal(0, .02, len(z))
        order = rng.permutation(len(z))
        sparse = noisy.copy()
        sparse[order[:len(z)//2]] = np.nan
        very_sparse = noisy.copy()
        very_sparse[order[:int(.93*len(z))]] = np.nan
        cases = {"Exact depth": z, "Depth noise 2 cm": noisy, "50% holes + noise": sparse,
                 "93% holes + noise": very_sparse, "Depth scale +20%": z * 1.2}
        for name, values in cases.items():
            depth = np.full((480,640), np.nan, np.float32)
            depth[y, x] = values
            result, _, _, reprojection = estimate(pixels, projected, depth, k)
            if result is None:
                rows.append((name,trial,0,"","","",""))
                continue
            translation = result[:3,3]
            rows.append((name, trial, 1, np.linalg.norm(translation-truth)*100,
                         (np.linalg.norm(translation)/np.linalg.norm(truth)-1)*100,
                         angle(translation, truth), reprojection))
    with Path(output).open("x", encoding="utf-8", newline="") as handle:
        writer=csv.writer(handle)
        writer.writerow(("case","trial","valid","translation_error_cm","scale_error_pct",
                         "direction_error_deg","reprojection_median_px"))
        writer.writerows(rows)
    for name in dict.fromkeys(row[0] for row in rows):
        accepted = [row for row in rows if row[0]==name and row[2]]
        print(f"{name}: {len(accepted)}/60 valid", end="")
        for col, label in [(3,"translation_cm"),(4,"scale_error_pct"),(5,"direction_deg"),(6,"reprojection_px")]:
            values = [row[col] for row in accepted if row[col] != ""]
            if values:
                print(f"; {label} P50={np.median(values):.2f} P95={np.percentile(values,95):.2f}",end="")
        print()


if __name__ == "__main__":
    main(sys.argv[1])
