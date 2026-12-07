"""Measure the three shelving runs and counter from the service-area footage."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

run = Path(sys.argv[1])
out = run/"fixtures"
out.mkdir(exist_ok=True)
pred = run/"results/scene/preds"
world = np.load(pred/"registered_pcds.npy", mmap_mode="r")
conf = np.load(pred/"registered_confs.npy", mmap_mode="r")
alignment = json.loads((run/"cloud.json").read_text())
camera = json.loads((run/"camera.json").read_text())
# Pixel observations are recorded on a 270 x 480 preview of this footage.
references = {
    "left": (3, [(84,236),(138,234),(191,233),(218,231)]),
    "back": (25, [(144,231),(166,230),(205,229),(240,229)]),
    "right": (70, [(50,238),(110,238),(170,238),(214,238)]),
    "counter": (80, [(43,234),(75,233),(137,233),(191,233)])
}
if (camera["width"],camera["height"],len(camera["frames"])) != (720,1280,263):
    raise ValueError("Fixture frame annotations apply only to the 263-frame service-area recording")
points = {}
records = {}
for name,(index,pixels) in references.items():
    samples = []
    for x,y in pixels:
        u,v = round(x*224/270),round(y*398/480)-87
        patch = world[index,v-3:v+4,u-3:u+4]
        valid = (conf[index,v-3:v+4,u-3:u+4]>4)&np.isfinite(patch).all(-1)
        if valid.any():
            samples.append(np.median(patch[valid],axis=0))
    if name == "counter" and len(samples)<2:
        pose = np.array(camera["frames"][index*3]["camera_to_world"])
        rays = np.linalg.solve(np.array(camera["K"]), np.array([[x*720/270,y*1280/480,1] for x,y in pixels]).T).T @ pose[:3,:3].T
        points[name] = pose[:3,3]+rays*((.95-pose[2,3])/rays[:,2])[:,None]
        records[name] = dict(frame=index*3, preview_pixels=pixels, assumed_top_height_m=.95,
                             method="pixel rays intersect assumed countertop plane",world_points=points[name].tolist())
        continue
    if len(samples)<2:
        raise ValueError(f"Missing geometric support for {name}")
    points[name] = np.array(samples)@np.array(alignment["rotation"]).T*alignment["scale"]+alignment["offset"]
    records[name] = dict(frame=index*3,preview_pixels=pixels,world_points=points[name].tolist())
# The left shelf's long edge runs front to back. Sign is fixed by the counter view.
_,_,vectors=np.linalg.svd(points['left'][:,:2]-points['left'][:,:2].mean(0),full_matrices=False)
depth_axis=vectors[0]
if (points["back"][:,:2].mean(0)-points["counter"][:,:2].mean(0))@depth_axis<0:
    depth_axis *= -1
width_axis=np.array([depth_axis[1],-depth_axis[0]])
if (points["right"][:,:2].mean(0)-points["left"][:,:2].mean(0))@width_axis<0:
    width_axis *= -1
def position(side,axis):
    return float(np.median(points[side][:,:2]@axis))
width=position("right",width_axis)-position("left",width_axis)
depth=position("back",depth_axis)-position("counter",depth_axis)
if min(width,depth)<2:
    raise ValueError(f"Invalid footprint: {width}, {depth}")
# Choose texture patches containing a single material, without staff or lettering.
patches = {"floor":(3,[(100,356),(179,333),(225,416),(123,453)]),
           "counter_front":(80,[(133,237),(155,237),(155,250),(133,250)]),
           "rack_back":(3,[(70,210),(124,213),(124,229),(70,232)]),
           "shelf":(3,[(75,245),(125,242),(125,246),(75,251)])}
for name,(index,quad) in patches.items():
    frame=cv2.imread(str(run/"frames"/f"{index:04d}.jpg"))
    matrix=cv2.getPerspectiveTransform(np.float32(quad)*720/270,np.float32([[0,0],[255,0],[255,255],[0,255]]))
    image=cv2.warpPerspective(frame,matrix,(256,256))
    cv2.imwrite(str(out/(name+".png")),image)
(out/"measurements.json").write_text(json.dumps(dict(width=width,depth=depth,
    axes=[width_axis.tolist(),depth_axis.tolist()],observations=records,texture_patches=patches),indent=2))
print(width,depth)
