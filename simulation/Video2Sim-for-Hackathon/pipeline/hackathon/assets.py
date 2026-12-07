"""Prepare isolated IAIE product photos and masks for pipeline/generate.py."""
import argparse
import base64
import time
import io
import json
import os
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
import requests

catalog = json.loads(Path(__file__).with_name('catalog.json').read_text())
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('output', type=Path)
args = parser.parse_args()
root = args.output.resolve()
root.mkdir(parents=True, exist_ok=True)
canvas = io.BytesIO()
Image.new('RGB', (512, 512), 'white').save(canvas, 'PNG')


def prepare(key):
    folder = root / 'images' / key
    folder.mkdir(parents=True, exist_ok=True)
    photo, mask = folder / 'image.png', folder / 'mask.png'
    if not photo.exists():
        prompt = ('Edit the white canvas into an isolated realistic product photograph of '
                  + catalog[key][1] + '. Only one object centered, fully visible, fills 75% of frame, '
                  'on seamless pure white background, no cast shadow, no surface, no people or other objects. '
                  'Front three-quarter view from 30 degrees above, object resting in normal usage orientation.')
        for attempt in range(7):
            response = requests.post(os.environ['VLM_BASE_URL'].rstrip('/') + '/images/edits',
                headers={'Authorization': 'Bearer ' + os.environ['IAIE_TOKEN']},
                files={'image': ('canvas.png', canvas.getvalue(), 'image/png')},
                data={'model': os.environ.get('IAIE_IMAGE_MODEL', 'gpt-image-2'), 'prompt': prompt,
                      'size': '1024x1024', 'n': '1'}, timeout=360)
            if response.status_code != 429 or attempt == 6:
                break
            delay = response.headers.get('Retry-After', '')
            time.sleep(int(delay) if delay.isdecimal() else min(120, 20 * (attempt + 1)))
        response.raise_for_status()
        item = response.json()['data'][0]
        if item.get('b64_json'):
            data = base64.b64decode(item['b64_json'])
        else:
            download = requests.get(item['url'], timeout=120)
            download.raise_for_status()
            data = download.content
        tmp = folder / 'image.tmp'
        Image.open(io.BytesIO(data)).convert('RGB').save(tmp, 'PNG')
        tmp.replace(photo)
    rgb = np.array(Image.open(photo))
    # White studio backdrop. Seed GrabCut with bright background and saturated/dark foreground.
    level = rgb.min(axis=2)
    labels = np.where(level < 212, cv2.GC_PR_FGD, cv2.GC_PR_BGD).astype('uint8')
    labels[level < 150] = cv2.GC_FGD
    labels[level > 248] = cv2.GC_BGD
    labels[[0,-1],:] = labels[:,[0,-1]] = cv2.GC_BGD
    cv2.grabCut(rgb, labels, None, np.zeros((1,65)), np.zeros((1,65)), 4, cv2.GC_INIT_WITH_MASK)
    binary = (labels % 2).astype('uint8')
    _, connected, stats, _ = cv2.connectedComponentsWithStats(binary)
    silhouette = connected == (1 + np.argmax(stats[1:,cv2.CC_STAT_AREA]))
    if not .025 < silhouette.mean() < .85:
        raise ValueError(f'{key}: unexpected foreground area {silhouette.mean()}')
    Image.fromarray(silhouette.astype('uint8') * 255).save(mask)
    print('Prepared', key, flush=True)
    return dict(id=key,reconstruction_crop=str(photo),reconstruction_mask=str(mask))


objects = [prepare(key) for key in catalog]
(root / 'assets_input.json').write_text(json.dumps(dict(objects=objects), indent=2))
