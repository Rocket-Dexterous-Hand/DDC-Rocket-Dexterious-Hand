import os
"""Generate texture candidates on reconstructed planes and select them with IAIE."""
import argparse
import base64
import json
import os
import time
from pathlib import Path

import cv2
import numpy as np
from plyfile import PlyData
import requests

out = Path(os.environ['V2S_OUTPUT']).resolve()
parser = argparse.ArgumentParser()
parser.add_argument('experiment', type=Path, help='Reconstruction directory with video, cameras, boxes, PLY and review')
parser.add_argument('--prepare-only', action='store_true')
args = parser.parse_args()
src = args.experiment
camera = json.loads((src/'camera.json').read_text())
K = np.array(camera['K'])
boxes = json.loads((src/'boxes.json').read_text())['boxes']
review = {row['id']: row['status'] for row in json.loads((src/'review.json').read_text())['objects']}
walls = {b['name']: np.array(b['points']) for b in boxes if b['kind']=='wall' and review[b['name']]=='accept'}
all_points = np.concatenate(list(walls.values()))
minimum, maximum = all_points.min(0), all_points.max(0)
planes = {name: (corners.min(0), corners.max(0), int(np.argmin(np.ptp(corners, axis=0)))) for name,corners in walls.items()}
floor_max = maximum.copy()
floor_max[2] = minimum[2]
planes['floor'] = (minimum, floor_max, 2)
cloud = PlyData.read(src/'cloud.ply')['vertex'].data
xyz = np.column_stack([cloud[k] for k in 'xyz'])
cap = cv2.VideoCapture(str(src/'input.mp4'))
size = 256
candidates = {name: [] for name in planes}
for index in np.unique(np.linspace(0, len(camera['frames'])-1, 24).round().astype(int)):
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(index))
    ok, frame = cap.read()
    if not ok:
        continue
    h,w = frame.shape[:2]
    pose = np.array(camera['frames'][index]['camera_to_world'])
    projected = (xyz-pose[:3,3]) @ pose[:3,:3]
    projected = projected[projected[:,2]>.15]
    pixels = projected @ K.T
    xy = np.rint(pixels[:,:2]/pixels[:,2:]).astype(int)
    inside = (xy>=0).all(1) & (xy<[w,h]).all(1)
    depth = np.full((h,w), 1e4, np.float32)
    np.minimum.at(depth,(xy[inside,1],xy[inside,0]),projected[inside,2])
    depth = cv2.erode(depth, np.ones((9,9),np.uint8))
    for name,(lo,hi,normal) in planes.items():
        u,v = [axis for axis in range(3) if axis!=normal]
        point = np.broadcast_to((lo+hi)/2,(size,size,3)).copy()
        point[:,:,u] = np.linspace(lo[u],hi[u],size)[None,:]
        point[:,:,v] = np.linspace(hi[v],lo[v],size)[:,None]
        local = (point-pose[:3,3]) @ pose[:3,:3]
        image = local @ K.T
        uv = (image[:,:,:2]/np.maximum(image[:,:,2:],.01)).astype('f')
        nearest = cv2.remap(depth,uv,None,cv2.INTER_NEAREST,borderValue=1e4)
        valid = ((uv>=4)&(uv<[w-4,h-4])).all(2)&(local[:,:,2]>.15)&(abs(nearest-local[:,:,2])<.21)
        valid = cv2.erode(valid.astype(np.uint8),np.ones((5,5),np.uint8)).astype(bool)
        if valid.mean()<.04:
            continue
        color = cv2.remap(frame,uv,None,cv2.INTER_LINEAR)
        angle = abs(((lo+hi)/2-pose[:3,3])[normal])/np.linalg.norm((lo+hi)/2-pose[:3,3])
        candidates[name].append((valid.mean()*angle, int(index), color,valid))
matches={}
for name, views in candidates.items():
    samples=sorted(views,key=lambda item:item[0],reverse=True)[:8]
    if not samples:
        continue
    matches[name]=samples
    cards=[]
    for _,index,color,valid in samples:
        card=color.copy()
        card[~valid]=(79,29,87)
        cv2.putText(card,str(index),(8,24),0,.7,(0,255,255),2)
        cards.append(card)
    cards += [np.zeros_like(cards[0])]*((-len(cards))%4)
    cv2.imwrite(str(out/f'{name}_candidates.jpg'),np.vstack([np.hstack(cards[i:i+4]) for i in range(0,len(cards),4)]))
if args.prepare_only:
    raise SystemExit(0)
prompt=('Select a texture source for each named room plane from the rectified RGB panels. '
        'Purple pixels are missing. Prefer a clean matching surface with its real material pattern and no furniture. '
        'Return only JSON object keyed by exact plane name. Each value has integer frame printed on panel and '
        'patch [x0,y0,x1,y1] in local panel pixels 0 to 255 selecting a clean rectangle for missing areas. '
        'Use null for a plane with no reliable sample.')
content=[{'type':'text','text':prompt}]
for name in matches:
    data=base64.b64encode((out/f'{name}_candidates.jpg').read_bytes()).decode()
    content.extend([{'type':'text','text':name},{'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+data}}])
for attempt in range(3):
    response=requests.post(os.environ['VLM_BASE_URL'].rstrip('/')+'/chat/completions',
        headers={'Authorization':'Bearer '+os.environ['IAIE_TOKEN']},timeout=180,
        json={'model':os.getenv('IAIE_VLM_MODEL',os.environ['VLM_MODEL']),'messages':[{'role':'user','content':content}],'max_completion_tokens':1800})
    if response.status_code!=429 or attempt==2:
        break
    time.sleep(20*(attempt+1))
response.raise_for_status()
choice=json.loads(response.json()['choices'][0]['message']['content'].strip().removeprefix('```json').removesuffix('```'))
report={}
for name, samples in matches.items():
    if not choice.get(name):
        continue
    selected=choice[name]
    preferred=next(item for item in samples if item[1]==selected['frame'])
    _,_,color,valid=preferred
    x0,y0,x1,y1=np.clip(selected['patch'],0,size)
    patch=color[y0:y1,x0:x1]
    clean=valid[y0:y1,x0:x1]
    if patch.size==0 or min(patch.shape[:2])<8 or clean.mean()<.92:
        # Find a geometrically supported patch when VLM coordinates hit a hole.
        density=cv2.boxFilter(valid.astype('f'),-1,(25,25),borderType=cv2.BORDER_CONSTANT)
        y,x=np.unravel_index(density.argmax(),density.shape)
        if density[y,x]<.95:
            continue
        x0,y0,x1,y1=x-12,y-12,x+13,y+13
        patch=color[y0:y1,x0:x1]
        clean=valid[y0:y1,x0:x1]
    patch=cv2.inpaint(patch,(~clean).astype(np.uint8),3,cv2.INPAINT_TELEA)
    tile=np.vstack([np.hstack([patch,patch[:,::-1]]),np.hstack([patch[::-1],patch[::-1,::-1]])])
    texture=np.tile(tile,(size//tile.shape[0]+1,size//tile.shape[1]+1,1))[:size,:size].copy()
    filled=np.zeros_like(valid)
    for _,_,observed,mask in [preferred]+[item for item in samples if item[1]!=preferred[1]]:
        use=mask&~filled
        texture[use]=observed[use]
        filled|=mask
    cv2.imwrite(str(out/f'{name}.png'),texture)
    report[name]={'frame':preferred[1],'patch':[int(t) for t in (x0,y0,x1,y1)],'observed_fraction':float(filled.mean()),'normal_axis':planes[name][2]}
(out/'selection.json').write_text(json.dumps({'vlm':choice,'textures':report},indent=2))
if not report:
    raise SystemExit('No usable textures selected')
