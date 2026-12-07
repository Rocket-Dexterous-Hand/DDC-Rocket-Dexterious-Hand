import os
from pathlib import Path
from itertools import product, combinations
import json, cv2, numpy as np
from spatiallm.layout.layout import Layout
p=Path(os.environ['V2S_OUTPUT']).resolve()
boxes=Layout((p/"layout.txt").read_text()).to_boxes()
signs=np.array(list(product([-1,1], repeat=3)))
edges=[(i,j) for i,j in combinations(range(8),2) if sum(signs[i]!=signs[j])==1]
colors=[(40,185,255),(238,116,56),(90,220,90),(225,70,210),(40,210,170),(100,100,245)]
data=[]
for b in boxes:
    pts=(signs*b['scale']/2)@b['rotation'].T+b['center']
    label=b['label']; kind=b['class']
    idx=b['id']%1000
    color=(153,149,145) if kind=='wall' else (225,203,20) if kind=='window' else (90,65,240) if kind=='door' else colors[idx%len(colors)]
    data.append(dict(name=f'{label}_{idx}',kind=kind,points=pts.tolist(),color=color))
(p/'boxes.json').write_text(json.dumps(dict(boxes=data,edges=edges)))
