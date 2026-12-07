import os
from pathlib import Path
import json,sys
import cv2
import numpy as np
from PIL import Image
out = Path(os.environ['V2S_OUTPUT']).resolve()
if Path(os.environ['SAM3_CHECKPOINT']).is_dir():
    sys.path.insert(0, os.environ['SAM3_WORKER_DIR'])
    from sam3_worker import Segmenter
    model = Segmenter(os.environ['SAM3_CHECKPOINT'], 'cuda')

    def detect_crop(path, prompt, folder):
        result = model.segment(dict(image=str(path), categories=[[prompt, 1, None]],
                                    mask_dir=str(folder / 'masks')))
        return result['objects']
else:
    from sam3.model_builder import build_sam3_image_model
    from sam3.model.sam3_image_processor import Sam3Processor

    processor = Sam3Processor(build_sam3_image_model(checkpoint_path=os.environ['SAM3_CHECKPOINT']))

    def detect(state, prompt, folder):
        result = processor.set_text_prompt(state=state, prompt=prompt)
        objects = []
        for index, tensor in enumerate(result['masks']):
            mask = tensor.detach().cpu().numpy().squeeze().astype(bool)
            ys, xs = np.nonzero(mask)
            if not len(xs):
                continue
            path = folder / f'mask_{prompt.replace("/", "_")}_{index}.png'
            Image.fromarray(mask).save(path)
            objects.append(dict(mask=str(path), mask_bbox_px=[xs.min(), ys.min(), xs.max()+1, ys.max()+1]))
        return objects

    def detect_crop(path, prompt, folder):
        return detect(processor.set_image(Image.open(path).convert('RGB')), prompt, folder)

cap=cv2.VideoCapture(str(out/'input.mp4'))
regions=json.loads((out/'regions.json').read_text())
objects=[]
for row in json.loads((out/'review.json').read_text())['objects']:
    name=row['id'];label=name.rsplit('_',1)[0]
    correction=row.get('correction') or {}
    if not correction and row.get('suggested_class'):
        correction={k:row[k] for k in ('suggested_class','evidence_frame') if k in row}
    if row['status']!='accept' and not correction:continue
    if label in ('wall','door','window'):continue
    if correction: label=correction['suggested_class'].replace('_',' ')
    if label in ('floor','wall','window','door','ceiling'):continue
    if correction and any(word in label for word in ('light','lamp','pendant','chandelier')):
        label='ceiling lamp'
    frame=correction.get('evidence_frame',row['frame'])
    other_views = sorted(regions[name], key=lambda f: abs(int(f)-frame))
    for frame in dict.fromkeys([frame] + [int(f) for f in other_views]):
        if str(frame) not in regions[name]:
            continue
        cap.set(cv2.CAP_PROP_POS_FRAMES,frame)
        ok,img=cap.read();assert ok
        l,t,r,b=regions[name][str(frame)]
        pad=int(.35*max(r-l,b-t))+12
        x=max(0,l-pad);y=max(0,t-pad)
        crop=img[y:b+pad,x:r+pad]
        folder=out/name;folder.mkdir(exist_ok=True)
        path=folder/'crop.png';cv2.imwrite(str(path),crop)
        candidates = detect_crop(path, label, folder)
        def iou(obj):
            a,c,d,e=obj['mask_bbox_px']
            inter=max(0,min(d,r-x)-max(a,l-x))*max(0,min(e,b-y)-max(c,t-y))
            return inter/max(1,(d-a)*(e-c)+(r-l)*(b-t)-inter)
        aliases = {
            'nightstand': ('bedside table', 'white bedside cabinet', 'drawer cabinet', 'small white table'),
            'ceiling lamp': ('pendant light', 'hanging lamp', 'light fixture'),
        }
        for alternate in aliases.get(label, ()):
            if candidates and max(map(iou, candidates)) > .15:
                break
            candidates.extend(detect_crop(path, alternate, folder))
        if candidates:
            best = max(candidates, key=iou)
            if iou(best) > .15:
                break
    else:
        raise ValueError(f"No matching SAM3 mask for {name} in the available evidence")
    objects.append(dict(id=(label.replace(" ","_")+"_"+name.rsplit("_",1)[1]) if correction else name,source_box=name,crop_origin=[x,y],reconstruction_crop=str(path),reconstruction_mask=best['mask'],support='ceiling' if correction and ('light' in label or 'lamp' in label) else row['support'],frame=frame,box_iou=float(iou(best)), mount_pixel=[float(x+(best['mask_bbox_px'][0]+best['mask_bbox_px'][2])/2), float(y+best['mask_bbox_px'][1])]))
(out/'assets_input.json').write_text(json.dumps(dict(objects=objects),indent=2))
