"""Sample the reconstructed cloud onto individually editable floor and wall meshes."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from plyfile import PlyData
from scipy.spatial import ConvexHull
from scipy.ndimage import distance_transform_edt

run = Path(sys.argv[1])
out = run / "architecture"
out.mkdir(exist_ok=True)
vertices = PlyData.read(run/"cloud.ply")["vertex"].data
xyz = np.column_stack([vertices[k] for k in "xyz"])
rgb = np.column_stack([vertices[k] for k in ("red","green","blue")])
walls = [b for b in json.loads((run/"boxes.json").read_text())["boxes"] if b["kind"]=="wall"]
planes = []

def add_surface(name, polygon, u, v, thickness):
    origin = polygon[0]
    basis = np.stack([u,v],axis=1)
    projected = (polygon-origin) @ basis
    lower, upper = projected.min(0), projected.max(0)
    extent = upper-lower
    shape = np.maximum(8,np.ceil(extent*48).astype(int))
    normal = np.cross(u,v)
    close = abs((xyz-origin) @ normal) < .13
    pixels = ((xyz[close]-origin) @ basis-lower)/extent
    inside = ((pixels>=0)&(pixels<=1)).all(1)
    col,row = np.minimum((pixels[inside]*shape).astype(int),shape-1).T
    index = (shape[1]-1-row)*shape[0]+col
    counts = np.bincount(index,minlength=int(np.prod(shape))).reshape(shape[::-1])
    observed = counts>0
    # Short isolated strips often come from adjacent furniture or a crossing plane.
    if not observed.any() or (name!="floor" and observed.mean()<.09):
        return
    sums = [np.bincount(index,weights=c,minlength=counts.size).reshape(counts.shape)
            for c in rgb[close][inside].T]
    atlas = np.stack(sums,axis=-1)/np.maximum(counts,1)[...,None]
    nearest = distance_transform_edt(~observed,return_distances=False,return_indices=True)
    atlas = atlas[tuple(nearest)].astype("uint8")
    cv2.imwrite(str(out/(name+".png")),atlas[:,:,::-1])
    planes.append(dict(name=name,vertices=polygon.tolist(),uv=((projected-lower)/extent).tolist(),
                       thickness=thickness,observed_fraction=float(observed.mean())))

corners = np.concatenate([np.array(w["points"]) for w in walls])
footprint = corners[ConvexHull(corners[:,:2]).vertices].copy()
floor_points = xyz[(xyz[:,2]>=-.2)&(xyz[:,2]<=.25)]
footprint[:,2] = np.median(floor_points[:,2]) if len(floor_points) else corners[:,2].min()
add_surface("floor",footprint,np.array([1.,0,0]),np.array([0.,1,0]),.08)
for wall in walls:
    pts = np.array(wall["points"])
    a,b = pts[0].copy(),pts[4].copy()
    a[2]=b[2]=footprint[0,2]
    along = b-a
    if np.linalg.norm(along)<.05:
        continue
    height = np.array([0,0,pts[:,2].max()-a[2]])
    add_surface(wall["name"],np.stack([a,b,b+height,a+height]),along/np.linalg.norm(along),
                np.array([0.,0,1]),.08)
(out/"planes.json").write_text(json.dumps(planes,indent=2))
