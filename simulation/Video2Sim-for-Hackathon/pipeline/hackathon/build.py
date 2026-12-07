"""blender -b textured/room.blend -P build.py -- OUTPUT [--seed N]"""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0,str(Path(__file__).resolve().parent))
from sample import AISLE_WIDTH, AISLE_Y, CATALOG, DESK_DEPTH, DESK_HEIGHT, DESK_WIDTH, sample
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from lighting import gantries
from hall_style import architecture, hall_walls, corners, overview_camera, surface

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('output',type=Path)
parser.add_argument('--seed',type=int,default=42)
args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
root = args.output.resolve()
s = bpy.context.scene
tables = sample(args.seed)
floor = s.objects['floor']
z0 = max((floor.matrix_world@Vector(c)).z for c in floor.bound_box)


def vertices(obj):
    coords = np.empty(len(obj.data.vertices)*3,dtype=np.float32)
    obj.data.vertices.foreach_get('co',coords)
    world = np.array(obj.matrix_world)
    return coords.reshape(-1,3) @ world[:3,:3].T + world[:3,3]


def normalized_mesh(obj, key, dimensions):
    pts = vertices(obj)
    # Align the dominant horizontal direction before fitting the measured footprint.
    if key in ('notebook','devboard','bottle'):
        _, axes = np.linalg.eigh(np.cov(pts.T))
        vertical = axes[:, -1 if key=='bottle' else 0]
        if vertical[2]<0:
            vertical *= -1
        rotation = Vector(vertical).rotation_difference(Vector((0,0,1))).to_matrix()
        pts = pts @ np.array(rotation).T
    _, axes = np.linalg.eigh(np.cov(pts[:,:2].T))
    axis = axes[:, -1 if dimensions[0]>=dimensions[1] else 0]
    basis = np.array([axis,[-axis[1],axis[0]]])
    pts[:,:2] = pts[:,:2] @ basis.T
    if key in ('laptop','chair'):
        upper = pts[pts[:,2]>np.quantile(pts[:,2],.85)]
        if upper[:,1].mean() > (pts[:,1].min()+pts[:,1].max())/2:
            pts[:,:2] *= -1
    lo,hi = pts.min(0),pts.max(0)
    pts -= [(hi[0]+lo[0])/2,(hi[1]+lo[1])/2,lo[2]]
    pts *= np.array(dimensions)/(hi-lo)
    mesh = obj.data.copy()
    mesh.name = key
    mesh.vertices.foreach_set('co',pts.astype(np.float32).ravel())
    mesh.update()
    return mesh


def material(name,color):
    mat=bpy.data.materials.new(name)
    mat.diffuse_color=(*color,1)
    mat.use_nodes=True
    mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value=(*color,1)
    return mat


def block(name,size,mat):
    bpy.ops.mesh.primitive_cube_add(size=1)
    obj=bpy.context.object
    obj.data.transform(Matrix.Diagonal(Vector((*size,1))))
    obj.data.materials.append(mat)
    bevel=obj.modifiers.new('Rounded edges','BEVEL')
    bevel.width=.007
    bevel.segments=2
    bpy.ops.object.modifier_apply(modifier=bevel.name)
    mesh=obj.data
    mesh.name=name
    bpy.data.objects.remove(obj,do_unlink=True)
    return mesh


def place(group,mesh,name,x,y,z,yaw=0):
    obj=bpy.data.objects.new(name,mesh)
    group.objects.link(obj)
    obj.location=(x,y,z)
    obj.rotation_euler.z=yaw
    return obj


# Reuse the recovered chair geometry. Each sampled seat is a linked mesh instance.
chair_source=s.objects['chair_0'].children[0]
chair=normalized_mesh(chair_source,'chair',(.41,.43,.83))
chair_finish=material('Chair / matte black',(.012,.013,.016))
chair_finish.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value=.8
chair.materials.clear()
chair.materials.append(chair_finish)
for name in ('chair_0','chair_3'):
    obj=s.objects[name]
    for child in list(obj.children_recursive):
        bpy.data.objects.remove(child,do_unlink=True)
    bpy.data.objects.remove(obj,do_unlink=True)

assets={}
for key,entry in CATALOG.items():
    bpy.ops.import_scene.gltf(filepath=str(root/'assets'/(key+'.glb')))
    imported=list(bpy.context.selected_objects)
    meshes=[o for o in imported if o.type=='MESH']
    if len(meshes)!=1:
        raise ValueError(f'{key} has {len(meshes)} mesh parts, expected one')
    assets[key]=normalized_mesh(meshes[0],key,entry[2:])
    for obj in imported:
        bpy.data.objects.remove(obj,do_unlink=True)

style_dir=root/'video_style'
profile=json.loads((style_dir/'profile.json').read_text())
mats={key:surface(style_dir,profile,key,roughness,scale) for key,roughness,scale in [
    ('desk_cloth',.88,3),('floor_finish',.65,1.2),('wall_panel',.76,.45),
    ('hall_panel',.78,.75),('room_door',.62,.5),('stage_fascia',.88,2),('led',.4,1)]}
top=block('Tabletop',(DESK_DEPTH,DESK_WIDTH,.038),mats['desk_cloth'])
leg=block('Table leg',(.042,.042,DESK_HEIGHT-.038),material('Graphite steel',(.072,.078,.086)))
cloth=block('Desk cloth skirt',(DESK_DEPTH-.015,DESK_WIDTH-.015,.32),mats['desk_cloth'])
occupied=[]
for table in tables:
    group=bpy.data.collections.new(table['id'])
    s.collection.children.link(group)
    x,y=table['x'],table['y']
    z=z0+DESK_HEIGHT
    place(group,top,group.name+'_top',x,y,z-.019)
    place(group,cloth,group.name+'_cloth',x,y,z-.18)
    for dx in (-1,1):
        for dy in (-1,1):
            place(group,leg,group.name+'_leg',x+dx*(DESK_DEPTH/2-.055),
                  y+dy*(DESK_WIDTH/2-.055),z0+(DESK_HEIGHT-.038)/2)
    occupied.append((group.name,x,y,DESK_DEPTH/2,DESK_WIDTH/2))
    for i,c in enumerate(table['chairs']):
        place(group,chair,f'{group.name}_chair_{i+1}',c['x'],c['y'],z0,c['yaw'])
        co,si=abs(math.cos(c['yaw'])),abs(math.sin(c['yaw']))
        occupied.append((group.name,c['x'],c['y'],(.41*co+.43*si)/2,(.41*si+.43*co)/2))
    for item in table['items']:
        key=item['key']
        place(group,assets[key],f'{group.name}_{key}',x+item['v'],y-item['u'],z,item['yaw']-math.pi/2)

# Check occupied XY envelopes against the aisle, floor, architectural walls and each other.
def bounds(obj):
    pts=np.array([list(obj.matrix_world@Vector(c)) for c in obj.bound_box])[:,:2]
    return pts.min(0),pts.max(0)

work=[min(x-hx for _,x,y,hx,hy in occupied),min(y-hy for _,x,y,hx,hy in occupied),
      max(x+hx for _,x,y,hx,hy in occupied),max(y+hy for _,x,y,hx,hy in occupied)]
zones=architecture(s,floor,profile,mats,z0,AISLE_Y,work,style_dir)
bpy.context.view_layer.update()
middle_tables={table['id'] for table in tables if table['row'] in (2,3)}
middle_bounds=[(x-rx,x+rx) for name,x,y,rx,ry in occupied if name in middle_tables]
rig_extent=(min(lo for lo,hi in middle_bounds),max(hi for lo,hi in middle_bounds))
zones['lighting']=gantries(s,floor,AISLE_Y,z0,material,corners,rig_extent)
bpy.context.view_layer.update()
strip=material('Wall light / warm white',(.95,.87,.68))
strip_shader=strip.node_tree.nodes['Principled BSDF']
strip_shader.inputs['Emission Color'].default_value=(1,.91,.70,1)
strip_shader.inputs['Emission Strength'].default_value=3
zones['hall_walls']=hall_walls(floor,z0,mats['hall_panel'],strip)
bpy.context.view_layer.update()
floor_lo,floor_hi=bounds(floor)
walls=[bounds(obj) for obj in s.objects if obj.name.startswith('wall_')]
for i,(name,x,y,rx,ry) in enumerate(occupied):
    lo=np.array([x-rx,y-ry]);hi=np.array([x+rx,y+ry])
    assert np.all(lo>=floor_lo) and np.all(hi<=floor_hi),name
    assert abs(y-AISLE_Y)-ry>=AISLE_WIDTH/2-1e-6,name
    assert all(not (np.all(hi>wlo) and np.all(whi>lo)) for wlo,whi in walls),name
    for other,ox,oy,orx,ory in occupied[:i]:
        assert abs(x-ox)>=rx+orx or abs(y-oy)>=ry+ory,(name,other)
(root/'layout.json').write_text(json.dumps(dict(seed=args.seed,aisle_width_m=AISLE_WIDTH,
    aisle_center_y=AISLE_Y,floor_z=z0,desk_dimensions_m=[DESK_DEPTH,DESK_WIDTH,DESK_HEIGHT],
    zones=zones,catalog=CATALOG,tables=tables),indent=2,ensure_ascii=False))
s.render.resolution_x=2000
s.render.resolution_y=1500
s.render.resolution_percentage=100
s.cycles.samples=12
bpy.context.view_layer.update()
meshes=[o for o in s.objects if o.type=='MESH' and not o.hide_render]
points=np.concatenate([corners(o) for o in meshes])
overhead=overview_camera(s,'全区俯视',(0,0,1),points)
oblique=overview_camera(s,'全区面向舞台',(-.62,.18,1),points)
room=[o for o in meshes if o.name.startswith('Room /')]
room_view=overview_camera(s,'右侧房间',(-.56,1,.25),np.concatenate([corners(o) for o in room]))
detail=bpy.data.collections['right_2_3']
desk_view=overview_camera(s,'桌面',(-.45,.24,1),np.concatenate([corners(o) for o in detail.objects]))
s.camera=overhead
s.render.filepath='//overhead.png'
bpy.context.preferences.filepaths.save_version=0
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(root/'hall.blend'))
for cam,filename in [(overhead,'overhead'),(oblique,'overview'),(desk_view,'desk'),(room_view,'room_detail')]:
    s.camera=cam
    if cam in (desk_view,room_view):
        # Keep the floor and nearby seats continuous in this close-up.
        # Move the orthographic camera near the target to avoid intervening high walls.
        pts=np.concatenate([corners(o) for o in (detail.objects if cam==desk_view else room)])
        outward=np.array(cam.rotation_euler.to_matrix())[:,2]
        nearest=((np.array(cam.location)-pts)@outward).min()
        cam.location-=Vector(outward)*max(0,nearest-.5)
    if cam==room_view:
        s.objects['wall_12'].hide_render=True  # Adjoining hall partition crosses the detail camera sightline.
    s.render.filepath=str(root/(filename+'.png'))
    bpy.ops.render.render(write_still=True)
