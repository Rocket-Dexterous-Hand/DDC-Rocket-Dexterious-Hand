"""Extract main-stage material swatches and estimate the platform from video landmarks."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('run', type=Path)
parser.add_argument('output', type=Path)
args = parser.parse_args()
out = args.output / 'video_style'
out.mkdir(parents=True, exist_ok=True)
cap = cv2.VideoCapture(str(args.run / 'input.mp4'))
camera = json.loads((args.run / 'camera.json').read_text())
# Coordinates on a 360 by 640 portrait reference. Input frame indices count from zero.
swatches = {
    'wall_panel': (660, [(60,229),(175,175),(175,256),(60,275)]),
    'room_door': (690, [(298,185),(351,159),(351,326),(298,319)]),
    'desk_cloth': (180, [(9,435),(30,432),(26,451),(8,456)]),
    'floor_finish': (570, [(225,541),(271,525),(307,553),(255,577)]),
    'stage_fascia': (96, [(224,392),(267,391),(266,404),(222,403)]),
    'led': (96, [(85,284),(350,268),(350,357),(84,368)]),
}
profile = {}
for key,(frame,quad) in swatches.items():
    cap.set(cv2.CAP_PROP_POS_FRAMES,frame)
    ok,img=cap.read()
    if not ok:
        raise ValueError(frame)
    src=np.float32(quad)*[img.shape[1]/360,img.shape[0]/640]
    width,height=(768,250) if key=='led' else (192,192)
    dst=np.float32([(0,0),(width-1,0),(width-1,height-1),(0,height-1)])
    patch=cv2.warpPerspective(img,cv2.getPerspectiveTransform(src.astype('f'),dst),(width,height))
    if key=='led':
        # The lower left is occluded by attendees. Fill only those pixels from nearby blue screen.
        hsv=cv2.cvtColor(patch,cv2.COLOR_BGR2HSV)
        yy,xx=np.indices(hsv.shape[:2])
        occluded=(yy>height*.77)&(xx<width*.49)&((hsv[:,:,2]<135)|(hsv[:,:,1]<115))
        patch=cv2.inpaint(patch,cv2.dilate(occluded.astype('uint8'),np.ones((7,7),'uint8')),5,cv2.INPAINT_TELEA)
    else:
        patch=cv2.GaussianBlur(patch,(3,3),0)
        # Remove illumination gradients before repeating a video crop over a large plane.
        smooth=cv2.GaussianBlur(patch.astype('float32'),(0,0),15)
        base=np.median(patch,axis=(0,1))
        patch=np.clip(base+(patch-smooth)*.85+(smooth-base)*.12,0,255).astype('uint8')
        patch=np.vstack((patch,patch[::-1]))
        patch=np.hstack((patch,patch[:,::-1]))
    cv2.imwrite(str(out/(key+'.png')),patch)
    profile[key]=dict(frame=frame,quad_360x640=quad,median_srgb=np.median(patch[:,:,::-1],axis=(0,1)).tolist())
cap.release()
# Frame 96 gives a near-frontal view. Intersect rays through the inferred
# rear ground line and front lip with the floor in the recovered camera track.
frame=96
pose=np.array(camera['frames'][frame]['camera_to_world'])
K=np.array(camera['K'])
floor_z=min(min(p[2] for p in b['points']) for b in json.loads((args.run/'boxes.json').read_text())['boxes'] if b['name']=='wall_0')
def ground(u,v):
    ray=pose[:3,:3]@np.linalg.solve(K,[u*camera['width']/240,v*camera['height']/426,1])
    t=(floor_z-pose[2,3])/ray[2]
    if t<=0:
        raise ValueError('Landmark behind camera')
    return (pose[:3,3]+t*ray)[:2]
rear=np.array([ground(x,269) for x in (54,233)])
front=np.array([ground(x,278) for x in (54,233)])
axis=rear[1]-rear[0]
normal=np.array([-axis[1],axis[0]])/np.linalg.norm(axis)
profile['stage']=dict(frame=frame,reference_size=[240,426],edge_x=[54,233],rear_y=269,front_y=278,
    width_m=float(np.linalg.norm(axis)),depth_m=float(abs((rear-front).mean(0)@normal)),
    height_m=.38,method='Ground-plane ray intersections. Partly occluded front lip and rear line are inferred; platform height is assumed.')
# Rectify a clean patch between the upper light strips in the supplied wall reference.
reference=args.output/'墙壁采样.jpg'
photo=cv2.imread(str(reference))
if photo is None:
    raise FileNotFoundError(reference)
quad=np.float32([(443,222),(581,197),(581,238),(443,260)])
src=quad*np.float32([photo.shape[1]/640,photo.shape[0]/481])
dst=np.float32([(0,0),(255,0),(255,95),(0,95)])
swatch=cv2.warpPerspective(photo,cv2.getPerspectiveTransform(src,dst),(256,96))
smooth=cv2.GaussianBlur(swatch.astype('float32'),(0,0),12)
swatch=np.clip(np.median(swatch,axis=(0,1)) + swatch-smooth,0,255).astype('uint8')
swatch=np.hstack((swatch,swatch[:,::-1]))
cv2.imwrite(str(out/'hall_panel.png'),np.vstack((swatch,swatch[::-1])))
profile['hall_panel']=dict(reference=reference.name,quad_640x481=quad.tolist())
(out/'profile.json').write_text(json.dumps(profile,indent=2))
print(profile['stage'])
