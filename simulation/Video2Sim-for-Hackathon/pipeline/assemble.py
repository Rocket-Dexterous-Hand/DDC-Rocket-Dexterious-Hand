import os
"""Build a fresh scene from the reviewed architecture and generated GLBs."""
import json,math
from pathlib import Path
import bpy
import numpy as np
from mathutils import Vector
out=Path(os.environ['V2S_OUTPUT']).resolve()
source=out
accepted={o['id']:o for o in json.loads((out/'review.json').read_text())['objects'] if o['status']=='accept'}
boxes={o['name']:np.array(o['points']) for o in json.loads((source/'boxes.json').read_text())['boxes']}
bpy.ops.wm.read_factory_settings(use_empty=True)
def solid(name,center,size,color):
    bpy.ops.mesh.primitive_cube_add(size=1,location=center)
    obj=bpy.context.object;obj.name=name;obj.dimensions=size
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    material=bpy.data.materials.new(name);material.diffuse_color=(*color,1)
    obj.data.materials.append(material)
    return obj
walls={}
for name in accepted:
    if not name.startswith('wall_'):continue
    corners=boxes[name]
    walls[name]=solid(name,corners.mean(0),np.maximum(np.ptp(corners,axis=0),.12),(.72,.76,.74))
bounds=np.concatenate([boxes[k] for k in walls]);lo=bounds.min(0);hi=bounds.max(0)
floor_z=lo[2]
floor=solid('floor',(*(lo+hi)[:2]/2,floor_z-.05),(*(hi-lo)[:2],.1),(.43,.32,.23))
for name,row in accepted.items():
    if not name.startswith(('window_','door_')):continue
    wall=walls[row['support']];corners=boxes[name];center=corners.mean(0);size=np.ptp(corners,axis=0)
    thin=np.argmin(size[:2]);wide=1-thin
    size[thin]=.36
    cutter=solid('opening',center,size,(1,1,1))
    mod=wall.modifiers.new('opening','BOOLEAN');mod.object=cutter;mod.operation='DIFFERENCE'
    bpy.context.view_layer.objects.active=wall;bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(cutter,do_unlink=True)
    for axis in (wide,2):
        for sign in (-1,1):
            dims=size.copy();dims[thin]=.14;dims[axis]=.055
            pos=center.copy();pos[axis]+=sign*(size[axis]-.055)/2
            trim=solid(name+'_frame',pos,dims,(.94,.94,.93))
            world=trim.matrix_world.copy();trim.parent=wall;trim.matrix_world=world
cameras = json.loads((out/'camera.json').read_text())
intrinsics = np.array(cameras['K'])
placement = {}

def ceiling_contact(frame, u, v, height):
    pose = np.array(cameras['frames'][frame]['camera_to_world'])
    origin = pose[:3, 3]
    direction = pose[:3, :3] @ np.linalg.solve(intrinsics, [u, v, 1])
    if abs(direction[2]) < 1e-7:
        raise ValueError(f'Frame {frame} ray is parallel to the ceiling')
    distance = (height - origin[2]) / direction[2]
    if distance <= 0:
        raise ValueError(f'Ceiling is behind frame {frame} camera')
    return origin + distance * direction

inputs=json.loads((out/'localized.json').read_text())['objects']
for item in inputs:
    name=item['id'];p=out/'assets'/(name+'.glb')
    bpy.ops.import_scene.gltf(filepath=str(p))
    meshes=[ob for ob in bpy.context.selected_objects if ob.type=='MESH']
    pts=np.concatenate([np.array([ob.matrix_world@v.co for v in ob.data.vertices]) for ob in meshes])
    corners=boxes[item['source_box']];center=corners.mean(0)
    # The stored corner order enumerates the signed local X,Y,Z axes.
    xaxis=corners[4]-corners[0];yaxis=corners[2]-corners[0]
    size=np.array([np.linalg.norm(xaxis),np.linalg.norm(yaxis),np.linalg.norm(corners[1]-corners[0])])
    yaw=math.atan2(xaxis[1],xaxis[0])
    if "corrected_bounds" in item:
        low,high=np.array(item["corrected_bounds"]);center=(low+high)/2;size=high-low;yaw=0.
    turn=math.pi/2 if (np.ptp(pts[:,0])>np.ptp(pts[:,1]))!=(size[0]>size[1]) else 0
    def rotation(angle):
        c,s=math.cos(angle),math.sin(angle)
        return np.array([[c,-s,0],[s,c,0],[0,0,1]])
    oriented=pts@rotation(turn).T
    if name.startswith('bed_'):
        # Orient the taller headboard end toward the reviewed rear wall.
        high=oriented[oriented[:,2]>np.quantile(oriented[:,2],.94)]
        direction=(high.mean(0)-(oriented.min(0)+oriented.max(0))/2)@rotation(yaw).T
        if direction[1]<0:turn+=math.pi;oriented=pts@rotation(turn).T
    midpoint=(oriented.min(0)+oriented.max(0))/2
    scale=size[2]/np.ptp(oriented[:,2])
    parent=bpy.data.objects.new(name,None);bpy.context.collection.objects.link(parent)
    parent['support']=item['support']
    if item['support']=='floor':
        parent.parent=floor;parent.matrix_parent_inverse=floor.matrix_world.inverted()
        center[2]=floor_z+size[2]/2
    elif item['support']=='ceiling':
        center[2] = hi[2]-size[2]/2
    else:
        raise ValueError(item['support'])
    parent.location=center;parent.rotation_euler.z=yaw
    for mesh in meshes:
        world=mesh.matrix_world.copy()
        mesh.data=mesh.data.copy()
        for v in mesh.data.vertices:
            v.co=((np.array(world@v.co)@rotation(turn).T-midpoint)*scale).tolist()
        mesh.parent=parent;mesh.matrix_parent_inverse.identity()
        from mathutils import Matrix
        mesh.matrix_basis=Matrix.Identity(4)
    parent['source_glb']=p.name
    if item['support']=='ceiling':
        point = ceiling_contact(item['frame'], *item['mount_pixel'], hi[2])
        parent.location = (*point[:2], hi[2]-size[2]/2)
        placement[name] = dict(frame=item['frame'], mount_pixel=item['mount_pixel'],
                               ceiling_contact=point.tolist(), uniform_scale=float(scale))
(out/'placement.json').write_text(json.dumps(placement, indent=2))
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.object.camera_add(location=np.array(cameras['frames'][0]['camera_to_world'])[:3,3])
cam=bpy.context.object;cam.rotation_euler=(Vector((lo+hi)/2)-cam.location).to_track_quat('-Z','Y').to_euler()
cam.data.type='PERSP';cam.data.lens=17
scene=bpy.context.scene;scene.camera=cam;scene.render.engine='CYCLES'
scene.cycles.samples=16
scene.cycles.use_denoising=True
scene.world=bpy.data.worlds.new('Ambient')
scene.world.color=(.45,.45,.45)
bpy.ops.object.light_add(type='AREA',location=((lo[0]+hi[0])/2,(lo[1]+hi[1])/2,hi[2]-.1))
light=bpy.context.object
light.data.energy=600
light.data.shape='DISK'
light.data.size=5
light.rotation_euler=(Vector(floor.location)-light.location).to_track_quat('-Z','Y').to_euler()
scene.display.shading.color_type='MATERIAL';scene.display.shading.show_cavity=True
scene.render.resolution_x=960;scene.render.resolution_y=720;scene.render.resolution_percentage=100
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from overview import frame_overhead
bpy.context.view_layer.update()
frame_overhead(scene, cam)
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(out/'room.blend'))
scene.render.filepath=str(out/'room.png');bpy.ops.render.render(write_still=True)
