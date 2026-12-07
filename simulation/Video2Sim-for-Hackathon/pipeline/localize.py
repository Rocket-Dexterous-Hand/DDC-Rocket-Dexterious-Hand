import os
"""Refit corrected instances to masked RGB evidence in the aligned SLAM point cloud."""
import json
from pathlib import Path

import numpy as np
from PIL import Image
from plyfile import PlyData

out = Path(os.environ['V2S_OUTPUT']).resolve()
inputs = json.loads((out / 'assets_input.json').read_text())
boxes = {b['name']: np.array(b['points']) for b in json.loads((out / 'boxes.json').read_text())['boxes']}
camera = json.loads((out / 'camera.json').read_text())
data = PlyData.read(out / 'cloud.ply')['vertex'].data
xyz = np.column_stack([data[k] for k in 'xyz'])
for item in inputs['objects']:
    if item['source_box'] == item['id']:
        continue
    pose = np.array(camera['frames'][item['frame']]['camera_to_world'])
    projected = (xyz - pose[:3, 3]) @ pose[:3, :3]
    original = boxes[item['source_box']]
    prior = original.mean(axis=0)
    depth = (prior - pose[:3, 3]) @ pose[:3, 2]
    valid = (projected[:, 2] > .08) & (abs(projected[:, 2] - depth) < .65)
    uvz = projected[valid] @ np.array(camera['K']).T
    uv = np.rint(uvz[:, :2] / uvz[:, 2:] - item['crop_origin']).astype(int)
    mask = np.asarray(Image.open(item['reconstruction_mask']).convert('L')) > 0
    inside = (uv >= 0).all(1) & (uv < mask.shape[::-1]).all(1)
    selected = xyz[valid][inside][mask[uv[inside, 1], uv[inside, 0]]]
    if len(selected) >= 30:
        low, high = np.quantile(selected, [.03, .97], axis=0)
        if np.all(high-low > .04):
            item['corrected_bounds'] = [low.tolist(), high.tolist()]
    item['mask_points'] = len(selected)
(out/'localized.json').write_text(json.dumps(inputs, indent=2))
