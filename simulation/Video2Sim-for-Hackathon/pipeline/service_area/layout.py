"""Sample representative multiview measurements for an editable instance layout."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("run", type=Path)
parser.add_argument("--seed", type=int, default=42)
args = parser.parse_args()
run = args.run.resolve()
rng = np.random.default_rng(args.seed)
alignment = json.loads((run / "cloud.json").read_text())
pred = run / "results/scene/preds"
world = np.load(pred/"registered_pcds.npy", mmap_mode="r")
confidence = np.load(pred/"registered_confs.npy", mmap_mode="r")
groups = []
for path in sorted((run/"sampling").glob("frame_*/detections.json")):
    index = int(path.parent.name.split("_")[1]) // 3
    for row in json.loads(path.read_text())["objects"]:
        if row["score"] < .65:
            continue
        kind = {"shelving unit": "rack", "cardboard box": "box"}[row["category"]]
        mask = cv2.imread(row["mask"], cv2.IMREAD_GRAYSCALE)
        height, width = mask.shape
        h, w = confidence[index].shape
        scale = round(224*max(width,height)/min(width,height)) / max(width,height)
        rw, rh = round(width*scale), round(height*scale)
        mask = cv2.resize(mask, (rw,rh), interpolation=cv2.INTER_NEAREST)
        x, y = rw//2-w//2, rh//2-h//2
        valid = (mask[y:y+h,x:x+w]>0) & (confidence[index]>8)
        points = world[index][valid]
        points = points[np.isfinite(points).all(1)]
        if len(points)<80:
            continue
        points = points @ np.array(alignment["rotation"]).T * alignment["scale"] + alignment["offset"]
        low, high = np.quantile(points,[.04,.96],axis=0)
        points = points[((points>=low)&(points<=high)).all(1)]
        if len(points)<20:
            continue
        _, axes = np.linalg.eigh(np.cov(points[:,:2].T))
        axis = axes[:,-1]
        across = np.array([-axis[1],axis[0]])
        basis = np.stack([axis,across])
        planar = points[:,:2] @ basis.T
        half = np.ptp(planar,axis=0)/2
        center_xy = ((planar.min(0)+planar.max(0))/2) @ basis
        extent = high[2]-low[2]
        if extent < (.35 if kind=="rack" else .12):
            continue
        sample = dict(kind=kind, frame=index*3, center=[*center_xy,(high[2]+low[2])/2],
                      size=[2*half[0],max(2*half[1],extent*.35),extent],
                      yaw=float(np.arctan2(axis[1],axis[0])), score=row["score"])
        for group in groups:
            if group[0]["kind"]==kind and np.linalg.norm(np.array(group[0]["center"])-sample["center"]) < (.9 if kind=="rack" else .35):
                group.append(sample)
                break
        else:
            groups.append([sample])
instances = []
for group in groups:
    weights = np.array([r["score"]**2 for r in group])
    sample = dict(group[rng.choice(len(group),p=weights/weights.sum())])
    sample["observed_frames"] = sorted({r["frame"] for r in group})
    instances.append(sample)
(run/"sampling"/"layout.json").write_text(json.dumps(dict(seed=args.seed, instances=instances),indent=2))
