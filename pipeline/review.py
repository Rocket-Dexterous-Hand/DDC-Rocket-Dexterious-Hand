import os
from pathlib import Path
import base64,json,os,sys,time,requests
import cv2,numpy as np
from plyfile import PlyData
out=Path(os.environ['V2S_OUTPUT']).resolve()
scene=out
video=out
boxes=json.loads((scene/'boxes.json').read_text())['boxes']
camera=json.loads((video/'camera.json').read_text())
cap=cv2.VideoCapture(str(video/'input.mp4'))
points=PlyData.read(out/'cloud.ply')['vertex'].data
xyz=np.column_stack([points[k] for k in 'xyz'])
content=[]; regions={}; bounds={}
for box in boxes:
    name=box['name']; corners=np.array(box['points'])
    lower=corners.min(0); upper=corners.max(0)
    near=((xyz>=lower-.12)&(xyz<=upper+.12)).all(1)
    views=[];regions[name]={}
    for n in np.linspace(0,len(camera["frames"])-1,7).round().astype(int):
        transform=np.linalg.inv(camera['frames'][n]['camera_to_world'])
        pts=corners@transform[:3,:3].T+transform[:3,3]
        visible=pts[:,2]>.08
        cap.set(cv2.CAP_PROP_POS_FRAMES,n);ok,img=cap.read();assert ok
        if visible.any():
            pix=pts[visible]@np.array(camera['K']).T
            uv=pix[:,:2]/pix[:,2:]
            lo=np.maximum(uv.min(0),0); hi=np.minimum(uv.max(0),[img.shape[1]-1,img.shape[0]-1])
            if np.all(hi-lo>6):
                a,b=lo.astype(int),hi.astype(int)
                regions[name][str(n)]=[*a.tolist(),*b.tolist()]
                cv2.rectangle(img,a,b,(0,140,255),3)
        img=cv2.resize(img,(320,180))
        cv2.putText(img,str(n),(8,23),0,.65,(0,0,255),2)
        views.append(img)
    views.append(np.zeros_like(views[0]))
    panel=np.vstack([np.hstack(views[:4]),np.hstack(views[4:])])
    path=out/(name+'.jpg');cv2.imwrite(str(path),panel)
    content.extend([{'type':'text','text':f'{name}. Orange rectangle is the candidate projection; if absent it is out of view.'},{'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+base64.b64encode(path.read_bytes()).decode()}}])
    bounds[name]=[lower.tolist(),upper.tolist()]
(out/'regions.json').write_text(json.dumps(regions))
prompt='Review each proposed indoor entity independently using RGB evidence. Rooms may have open sides. Accept the instance when even one frame clearly shows the matching object at the projected location. Other frames where it is occluded, offscreen or ambiguous do not count against that positive evidence. If the proposed class is wrong but a different object is clear, retain the original class verdict and add a correction with suggested_class and evidence_frame for separate localization. Reject only for positive contrary evidence. Choose uncertain for insufficient evidence. For every candidate return JSON {"objects":[{"id":"exact name","status":"accept|reject|uncertain","reason":"brief visual evidence","frame":108,"support":"floor|ceiling|wall_N|another accepted object id|none"}]}. Choose frame showing the whole correct instance best, especially for furniture. Floor means rests on floor. For windows identify supporting wall id. Do not invent objects. Only JSON.'
(out/'review_evidence.json').write_text(json.dumps({'model':os.environ['VLM_MODEL'],'prompt':prompt,'panels':[b['name']+'.jpg' for b in boxes]},indent=2))
if sys.argv[1:] == ["--prepare-only"]:
    raise SystemExit(0)
for attempt in range(3):
    r=requests.post(os.environ['VLM_BASE_URL'].rstrip('/')+'/chat/completions',headers={'Authorization':'Bearer '+os.environ['IAIE_TOKEN']},json={'model':os.environ['VLM_MODEL'],'messages':[{'role':'user','content':[{'type':'text','text':prompt}]+content}],'max_completion_tokens':6000},timeout=300)
    if r.status_code != 429 or attempt == 2:
        break
    retry_after = r.headers.get("Retry-After", "")
    time.sleep(int(retry_after) if retry_after.isdecimal() else 15 * (attempt + 1))
r.raise_for_status()
s=r.json()['choices'][0]['message']['content'].strip().removeprefix('```json').removesuffix('```')
review=json.loads(s)
rows=review['objects']
assert sorted(row['id'] for row in rows)==sorted(bounds)
assert all(row['status'] in ('accept','reject','uncertain') for row in rows)
(out/'review.json').write_text(json.dumps(review,indent=2,ensure_ascii=False))
