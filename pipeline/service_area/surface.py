"""Sample source-frame textures onto SLAM triangles and render service-area views."""
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix

run = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
pred = run / "results/scene/preds"
world = np.load(pred / "registered_pcds.npy", mmap_mode="r")
confidence = np.load(pred / "registered_confs.npy", mmap_mode="r")
alignment = json.loads((run / "cloud.json").read_text())
camera = json.loads((run / "camera.json").read_text())
width, height = camera["width"], camera["height"]
resize = round(224 * max(width,height) / min(width,height)) / max(width,height)
rw, rh = round(width*resize), round(height*resize)
_, h, w, _ = world.shape
out = run / "sampled_scene"
out.mkdir(exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
records = []
for i in range(0, len(world), 3):
    step = 2
    v, u = np.mgrid[0:h:step, 0:w:step]
    uv = np.stack([(u+rw//2-w//2+.5)/rw, 1-(v+rh//2-h//2+.5)/rh], axis=-1)
    xyz = world[i,::step,::step] @ np.array(alignment["rotation"]).T
    xyz = xyz * alignment["scale"] + alignment["offset"]
    good = np.isfinite(xyz).all(-1) & (confidence[i,::step,::step] >= 8)
    idx = np.arange(good.size).reshape(good.shape)
    a,b,c,d = [t.ravel() for t in (idx[:-1,:-1],idx[:-1,1:],idx[1:,:-1],idx[1:,1:])]
    tri = np.concatenate([np.stack([a,c,b],1), np.stack([b,c,d],1)])
    tri = tri[good.ravel()[tri].all(1)]
    flat = xyz.reshape(-1,3)
    pts = flat[tri]
    tri = tri[(np.linalg.norm(pts-np.roll(pts,1,axis=1),axis=-1)<.35).all(1)]
    if not len(tri):
        continue
    used, remap = np.unique(tri, return_inverse=True)
    name = f"Video frame {3*i:04d}"
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(flat[used].tolist(), [], remap.reshape(-1,3).tolist())
    mesh.update()
    layer = mesh.uv_layers.new(name="Video pixels")
    layer.data.foreach_set("uv", np.ascontiguousarray(uv.reshape(-1,2)[tri.ravel()],dtype="f").ravel())
    obj = bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    source = run / "frames" / f"{i:04d}.jpg"
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(source))
    emit = nodes.new("ShaderNodeEmission")
    mat.node_tree.links.new(tex.outputs["Color"],emit.inputs[0])
    mat.node_tree.links.new(emit.outputs[0],nodes.get("Material Output").inputs["Surface"])
    mesh.materials.append(mat)
    records.append(dict(video_frame=3*i, image=str(source.relative_to(run)), triangles=len(tri)))
if not records:
    raise ValueError("No confident surfaces to render")
(out/"samples.json").write_text(json.dumps(records,indent=2))
bpy.ops.object.camera_add()
cam = bpy.context.object
scene.camera = cam
index = min(records, key=lambda r: abs(r["video_frame"]-len(camera["frames"])*.29))["video_frame"]
cam.matrix_world = Matrix(camera["frames"][index]["camera_to_world"]) @ Matrix.Diagonal([1,-1,-1,1])
cam.data.sensor_fit = "HORIZONTAL"
cam.data.lens = camera["K"][0][0]*36/min(width,height)
scene.render.resolution_x = scene.render.resolution_y = 850
scene.render.resolution_percentage = 100
scene.render.engine = "CYCLES"
scene.cycles.samples = 1
scene.view_settings.view_transform = "Standard"
scene.render.filepath = "//service_area.png"
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(out/"service_area.blend"))
bpy.ops.render.render(write_still=True)
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from overview import frame_overhead
scene.render.resolution_x, scene.render.resolution_y = 1200, 800
frame_overhead(scene,cam)
cam.data.clip_start = max(.01, cam.location.z-2.4)
scene.render.filepath = str(out/"full_area_top.png")
bpy.ops.render.render(write_still=True)
