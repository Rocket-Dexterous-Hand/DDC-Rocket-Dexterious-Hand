"""Run in Blender on the furnished hall, passing service_area.blend and an output directory."""
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0,str(Path(__file__).resolve().parent))
from hall_style import corners, overview_camera

service_path,output=map(lambda p:Path(p).resolve(),sys.argv[sys.argv.index('--')+1:])
output.mkdir(parents=True,exist_ok=True)
s=bpy.context.scene
def limits(objects):
    points=np.concatenate([corners(o) for o in objects])
    return points.min(0), points.max(0)

def resize_box(obj,lo,hi):
    lo,hi=np.array(lo),np.array(hi)
    obj.dimensions=hi-lo
    obj.location=(hi+lo)/2

floor=s.objects['floor']
old_lo,old_hi=limits([floor])
z=old_hi[2]
aisle=(s.objects['Left lighting gantry'].location.y+s.objects['Right lighting gantry'].location.y)/2
# Gantry vertices are stored in world coordinates.
aisle=sum(float(corners(s.objects[k+' lighting gantry'])[:,1].mean()) for k in ('Left','Right'))/2
tables=[o for o in s.objects if '_chair_' in o.name or o.name.endswith('_top')]
before_lo,before_hi=limits(tables)
gap=3.60
bank_shift=(gap-2.60)/2
extra_gap=.30
for bank in ('left','right'):
    for row in range(1,5):
        for column in range(1,6):
            name=f'{bank}_{row}_{column}'
            top=s.objects[name+'_top']
            side=1 if top.location.y>aisle else -1
            shift=side*(bank_shift+(column-1)*extra_gap)
            for obj in bpy.data.collections[name].objects:
                obj.location.y+=shift
for side,sign in [('Left',1),('Right',-1)]:
    for obj in bpy.data.collections['Lighting / '+side].objects:
        obj.location.y+=sign*(bank_shift+4*extra_gap)
bpy.context.view_layer.update()
work_lo,work_hi=limits(tables)
s['work_width_before_m']=float(before_hi[1]-before_lo[1])
s['work_width_m']=float(work_hi[1]-work_lo[1])
for bank in ('left','right'):
    tops=[s.objects[f'{bank}_1_{i}_top'] for i in range(1,6)]
    edge_gap=abs(tops[1].location.y-tops[0].location.y)-tops[0].dimensions.y
    assert abs(edge_gap-.45)<.001
    assert abs(abs(tops[0].location.y-aisle)-tops[0].dimensions.y/2-gap/2)<.001
s['desk_edge_gap_m']=float(edge_gap)
front=work_lo[0]-1.4
group=bpy.data.collections.new('服务区')
s.collection.children.link(group)
with bpy.data.libraries.load(str(service_path),link=False) as (src,dst):
    dst.objects=src.objects
imported=[]
for obj in dst.objects:
    if obj.type=='MESH':
        group.objects.link(obj)
        imported.append(obj)
    else:
        bpy.data.objects.remove(obj,do_unlink=True)
bpy.context.view_layer.update()
tile=next(o for o in imported if o.name.startswith('Blue floor'))
sl,sh=limits([tile])
width,depth=7.60,6.80
rig_edges=np.concatenate([corners(s.objects[k+' lighting gantry'])[:,1] for k in ('Left','Right')])
half=max(gap/2+depth+.38, float(np.max(np.abs(rig_edges-aisle)))+.90)
wall_clearance=.40
zone_gap=2*(half-depth-wall_clearance)
right_edge=aisle-zone_gap/2
back=front-width
scale=Matrix.Diagonal(Vector((width/(sh[0]-sl[0]),depth/(sh[1]-sl[1]),1,1)))
T=(Matrix.Translation(Vector((back,aisle+zone_gap/2,z))) @ scale
   @ Matrix.Translation(Vector((-sl[0],-sl[1],-sh[2]))))
for obj in imported:
    world=obj.matrix_world.copy()
    if obj.data.users>1:
        obj.data=obj.data.copy()
    obj.data.transform(world.inverted() @ T @ world)
    obj.data.update()
bpy.context.view_layer.update()
bl,bh=limits([tile])
assert np.allclose([bl[0],bh[0],bl[1],bh[2]],[back,front,aisle+zone_gap/2,z],atol=.001)

# Keep the doorway, frame and lever at their original dimensions. Extend the panels
# around the opening, using the existing depth/width of each wall as a minimum.
booth=[o for o in s.objects if o.name.startswith('Room /')]
blo,bhi=limits(booth)
door=s.objects['Room / lintel']
dl,dh=limits([door])
counter=s.objects['Curved countertop']
cl,ch=limits([counter])
counter_x=(cl[0]+ch[0])/2
def remap_x(x):
    old=[blo[0],dl[0],dh[0],bhi[0]]
    inner=counter_x-back-(dh[0]-dl[0])/2
    new=[0,inner,inner+dh[0]-dl[0],width]
    return np.interp(x,old,new)
for obj in booth:
    # Transform the box vertices directly, leaving the original facade UVs attached.
    transform=obj.matrix_world.copy()
    for v in obj.data.vertices:
        x,y,h=transform@v.co
        u=remap_x(x)
        v.co=(back+u,right_edge-(bhi[1]-y)*depth/(bhi[1]-blo[1]),h)
    obj.matrix_world=Matrix.Identity(4)
    obj.data.update()
bpy.data.objects.remove(s.objects['wall_12'],do_unlink=True)
bpy.context.view_layer.update()
house_lo,house_hi=limits(booth)
assert np.allclose([house_lo[0],house_hi[0],house_hi[1]],[back,front,aisle-zone_gap/2],atol=.001)

door_lo,door_hi=limits([s.objects['Room / recessed door']])
door_center=Vector((door_lo+door_hi)/2)
assert abs(door_center.x-counter_x)<.002 and door_center.y<cl[1]
assert cl[1]>aisle and door_center.y<aisle
# Extend the hall shell and trim the host floor beneath the service floor.
x0=back-.35
y0,y1=aisle-half,aisle+half
x1=old_hi[0]
for name,sign,edge,wall in [('Left',1,work_hi[1],y1),('Right',-1,work_lo[1],y0)]:
    rig_lo,rig_hi=limits([s.objects[name+' lighting gantry']])
    inside,outside=(rig_lo[1],rig_hi[1]) if sign==1 else (rig_hi[1],rig_lo[1])
    assert sign*(inside-edge)>.4 and sign*(wall-outside)>.4
resize_box(floor,(x0,y0,old_lo[2]),(x1,y1,z))
for obj in list(s.objects):
    name=obj.name
    if name.startswith(('wall_gantry_','Wall light / left','Wall light / right')):
        lo,hi=limits([obj])
        dy=(y1-old_hi[1]) if ('left' in name) else (y0-old_lo[1])
        resize_box(obj,(x0,lo[1]+dy,lo[2]),(x1,hi[1]+dy,hi[2]))
    elif name.startswith(('wall_stage_back','Wall light / stage')):
        lo,hi=limits([obj])
        resize_box(obj,(lo[0],lo[1]+y0-old_lo[1],lo[2]),(hi[0],hi[1]+y1-old_hi[1],hi[2]))
bpy.context.view_layer.update()
bpy.ops.mesh.primitive_cube_add(size=1)
cutter=bpy.context.object
resize_box(cutter,(bl[0],bl[1],old_lo[2]-1),(bh[0],bh[1],z+1))
bpy.context.view_layer.update()
mod=floor.modifiers.new('Service floor opening','BOOLEAN')
mod.object=cutter
mod.operation='DIFFERENCE'
bpy.context.view_layer.objects.active=floor
bpy.ops.object.modifier_apply(modifier=mod.name)
bpy.data.objects.remove(cutter,do_unlink=True)
s['service_source']=str(service_path)
s['shared_zone_width_m']=float(width)
s['shared_zone_depth_m']=float(depth)
s['central_aisle_m']=gap
s['service_to_booth_clear_m']=float(bl[1]-house_hi[1])
assert np.allclose([house_lo[1]-y0,y1-bh[1],bl[1]-house_hi[1]],
                   [wall_clearance,wall_clearance,zone_gap],atol=.001)
s['cross_aisle_m']=float(work_lo[0]-front)
s['imported_service_meshes']=len(imported)
bpy.context.view_layer.update()
points=np.concatenate([corners(o) for o in s.objects if o.type=='MESH' and not o.hide_render])
top=overview_camera(s,'联合场地 / 俯视',(0,0,1),points)
angle=overview_camera(s,'联合场地 / 全景',(-.64,.06,1),points)
# Match the portrait aspect of the expanded floor while keeping the stage up.
s.render.resolution_x=1800
s.render.resolution_y=2100
for camera in (top,angle):
    projected=points@np.array(camera.rotation_euler.to_matrix())
    ext=np.ptp(projected,axis=0)
    camera.data.ortho_scale=max(ext[0],ext[1]*1800/2100)*1.06
view=bpy.data.cameras.new('服务台看向展亭门')
eye=bpy.data.objects.new(view.name,view)
s.collection.objects.link(eye)
eye.location=(counter_x,ch[1]+2.25,z+1.85)
eye.rotation_euler=(door_center-eye.location).to_track_quat('-Z','Y').to_euler()
view.lens=25
s.camera=top
s.render.filepath='//overhead.png'
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(output/'hall_service.blend'))
for camera,name in [(top,'overhead'),(angle,'overview'),(eye,'counter_to_door')]:
    s.camera=camera
    if camera==eye:
        s.render.resolution_x,s.render.resolution_y=1600,1000
    s.render.filepath=str(output/(name+'.png'))
    bpy.ops.render.render(write_still=True)
print('Service meshes',len(imported),'zone',width,depth,'floor',z,'aisle',gap,'cross aisle',work_lo[0]-front)
