"""Assemble editable architecture and SAM 3D assets into the delivery scene."""
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

run = Path(sys.argv[sys.argv.index("--")+1]).resolve()
out = run / "final"
out.mkdir(exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.name = "Service area"
layout = json.loads((run/"sampling"/"layout.json").read_text())
planes = json.loads((run/"architecture"/"planes.json").read_text())
for plane in planes:
    name = plane["name"]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(plane["vertices"], [], [list(range(len(plane["vertices"])))])
    mesh.update()
    ob = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(ob)
    uv = mesh.uv_layers.new(name="Video samples")
    for loop in mesh.loops:
        uv.data[loop.index].uv = plane["uv"][loop.vertex_index]
    material = bpy.data.materials.new(name+" video texture")
    material.use_nodes = True
    nodes = material.node_tree.nodes
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(run/"architecture"/(name+".png")))
    material.node_tree.links.new(tex.outputs["Color"],nodes["Principled BSDF"].inputs["Base Color"])
    mesh.materials.append(material)
    ob["observed_texture_fraction"] = plane["observed_fraction"]
    solid = ob.modifiers.new("Thickness","SOLIDIFY")
    solid.thickness = plane["thickness"]
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.modifier_apply(modifier=solid.name)
floor_z = min(v.co.z for v in scene.objects["floor"].data.vertices) + .08
templates = {}
for i, row in enumerate(layout["instances"]):
    kind = row["kind"]
    if kind not in templates:
        bpy.ops.import_scene.gltf(filepath=str(run/"assets"/(kind+".glb")))
        parts = [ob for ob in bpy.context.selected_objects if ob.type=="MESH"]
        for ob in parts:
            matrix = ob.matrix_world.copy()
            ob.parent = None
            ob.data = ob.data.copy()
            ob.data.transform(matrix)
            ob.matrix_world.identity()
        points = [v.co for ob in parts for v in ob.data.vertices]
        lo = Vector(map(min,zip(*points)))
        hi = Vector(map(max,zip(*points)))
        center = (lo+hi)/2
        for ob in parts:
            for v in ob.data.vertices:
                v.co -= center
            for coll in list(ob.users_collection):
                coll.objects.unlink(ob)
        templates[kind] = [ob.data for ob in parts], hi-lo
    meshes, size = templates[kind]
    parent = bpy.data.objects.new(f"{kind}_{i:02d}",None)
    scene.collection.objects.link(parent)
    swap = size.y>size.x
    dx,dy,dz = row["size"]
    if swap:
        dx,dy = dy,dx
    parent.scale = (dx/max(size.x,.001),dy/max(size.y,.001),dz/max(size.z,.001))
    parent.location = row["center"]
    if kind == "rack":
        parent.location.z = floor_z + dz/2
    parent.rotation_euler.z = row["yaw"]+(math.pi/2 if swap else 0)
    parent["observed_frames"] = row["observed_frames"]
    for mesh in meshes:
        part = bpy.data.objects.new(kind,mesh)
        scene.collection.objects.link(part)
        part.parent = parent
bpy.context.view_layer.update()
for ob in list(scene.objects):
    if ob.type=="EMPTY" and not ob.children:
        bpy.data.objects.remove(ob,do_unlink=True)
scene.world=bpy.data.worlds.new("Ambient")
scene.world.color=(.65,.65,.65)
scene.render.engine="CYCLES"
scene.cycles.samples=12
scene.cycles.use_denoising=True
scene.render.resolution_x=1200
scene.render.resolution_y=850
scene.render.resolution_percentage=100
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from overview import frame_overhead
bpy.ops.object.camera_add()
cam=bpy.context.object
scene.camera=cam
frame_overhead(scene,cam)
center=cam.location.copy()
center.z=floor_z+.7
# Capture the horizontal floor extent before changing camera orientation.
width=cam.data.ortho_scale
cam.location=center+Vector((-9,-8,9))
cam.rotation_euler=(center-cam.location).to_track_quat("-Z","Y").to_euler()
cam.data.ortho_scale=width*1.25
for area in bpy.context.screen.areas:
    if area.type=="VIEW_3D":
        area.spaces.active.region_3d.view_perspective="CAMERA"
        area.spaces.active.shading.color_type="TEXTURE"
scene.render.filepath="//service_area.png"
bpy.context.preferences.filepaths.save_version=0
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(out/"service_area.blend"))
bpy.ops.render.render(write_still=True)
frame_overhead(scene,cam)
scene.render.filepath=str(out/"full_area_top.png")
bpy.ops.render.render(write_still=True)
