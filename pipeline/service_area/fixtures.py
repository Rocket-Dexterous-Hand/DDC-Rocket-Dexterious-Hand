"""Build the video-annotated three-sided shelving and counter in the service area."""
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

run = Path(sys.argv[sys.argv.index("--")+1]).resolve()
out = run/"final"
out.mkdir(exist_ok=True)
src = run/"fixtures"
m = json.loads((src/"measurements.json").read_text())
width,depth = m["width"],m["depth"]
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.name = "Service area"
def material(name,color,metal=0,texture=None):
    mat=bpy.data.materials.new(name)
    mat.diffuse_color=(*color,1)
    mat.use_nodes=True
    bs=mat.node_tree.nodes.get("Principled BSDF")
    bs.inputs["Base Color"].default_value=(*color,1)
    bs.inputs["Metallic"].default_value=metal
    bs.inputs["Roughness"].default_value=.52
    if texture:
        n=mat.node_tree.nodes
        tex=n.new("ShaderNodeTexImage")
        tex.image=bpy.data.images.load(str(src/(texture+".png")))
        coord=n.new("ShaderNodeTexCoord")
        scale=n.new("ShaderNodeVectorMath")
        scale.operation="MULTIPLY"
        scale.inputs[1].default_value=(5,6,1) if texture=="floor" else (1,1,1)
        mat.node_tree.links.new(coord.outputs["UV"],scale.inputs[0])
        mat.node_tree.links.new(scale.outputs[0],tex.inputs[0])
        mat.node_tree.links.new(tex.outputs[0],bs.inputs["Base Color"])
    return mat
steel=material("Galvanized uprights",(.59,.62,.65),.45)
shelf=material("Light metal shelf",(.62,.63,.62),.18,"shelf")
back=material("Dark shelving back",(.065,.065,.08),0,"rack_back")
floor=material("Video sampled blue floor",(.06,.12,.44),0,"floor")
front=material("Video sampled counter fascia",(.04,.05,.15),0,"counter_front")
top=material("Pale worktop",(.65,.65,.62))
carton=material("Cardboard",(.46,.265,.13))
tape=material("Packing tape",(.63,.44,.24))
white=material("White supplies",(.84,.82,.75))
def group(name):
    col=bpy.data.collections.new(name)
    s.collection.children.link(col)
    return col
def block(col,name,center,size,mat,yaw=0):
    bpy.ops.mesh.primitive_cube_add(size=1,location=center)
    o=bpy.context.object;o.name=name;o.dimensions=size
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    o.rotation_euler.z=yaw
    for c in list(o.users_collection):c.objects.unlink(o)
    col.objects.link(o)
    o.data.materials.append(mat)
    return o
def rack(label,cx,cy,length,angle,bays):
    col=group("Shelving - "+label)
    def piece(name,x,y,z,dx,dy,dz,mat):
        c,sn=math.cos(angle),math.sin(angle)
        return block(col,label+" "+name,(cx+c*x-sn*y,cy+sn*x+c*y,z),(dx,dy,dz),mat,angle)
    bay=length/bays
    for i in range(bays+1):
        x=-length/2+i*bay
        for y in [-.235,.235]:
            piece("upright",x,y,.81,.036,.036,1.62,steel)
    for i in range(bays):
        x=-length/2+(i+.5)*bay
        piece("back panel",x,.25,.79,bay-.035,.025,1.44,back)
        for z in (.12,.80,1.48):
            piece("shelf",x,0,z,bay-.025,.52,.047,shelf)
            piece("front lip",x,-.25,z-.022,bay-.025,.024,.083,steel)
        if i%2==1:
            for j in range(2):
                piece("supply carton",x+(j-.5)*.27,.01,.965,.24,.22,.28,white)
        elif i==0:
            piece("stored box",x,.02,.29,.39,.30,.29,carton)
    return col
rack("Rear",0,depth/2,width-.90,0,4)
rack("Left",-width/2,0,depth-.72,math.pi/2,3)
rack("Right",width/2,0,depth-.72,-math.pi/2,3)
col=group("Counter - open hall side")
length=width-1.25
# Keep the two ends at the original passage openings and bow toward the hall.
rise=.80
radius=length**2/(8*rise)+rise/2
half_angle=math.asin(length/(2*radius))
circle_y=-depth/2+radius-rise
def curved_counter(name,thickness,bottom,height,mat):
    verts=[];faces=[]
    for j in range(49):
        angle=-half_angle+2*half_angle*j/48
        for r,z in [(radius-thickness/2,bottom),(radius+thickness/2,bottom),
                    (radius+thickness/2,bottom+height),(radius-thickness/2,bottom+height)]:
            verts.append((r*math.sin(angle),circle_y-r*math.cos(angle),z))
        if j:
            k=4*(j-1)
            for side in range(4):
                nxt=(side+1)%4
                faces.append((k+side,k+4+side,k+4+nxt,k+nxt))
    faces.extend([(0,1,2,3),(195,194,193,192)])
    mesh=bpy.data.meshes.new(name);mesh.from_pydata(verts,[],faces);mesh.update()
    ob=bpy.data.objects.new(name,mesh);col.objects.link(ob);mesh.materials.append(mat)
    # Map the fascia along arc length so the original video texture follows the bend.
    uv=mesh.uv_layers.new(name="Arc length")
    for loop in mesh.loops:
        i=loop.vertex_index
        uv.data[loop.index].uv=(i//4/48,(verts[i][2]-bottom)/height)
    ob["estimated_arc_rise_m"]=rise
    ob["centerline_radius_m"]=radius
curved_counter("Curved counter base",.67,0,.87,front)
curved_counter("Curved countertop",.78,.87,.09,top)
ground=group("Floor including open hall apron")
block(ground,"Blue floor",(0,-1.25,-.055),(width+1.6,depth+4.1,.11),floor)
col=group("Floor supplies")
for i,(x,y,dx,dy,dz) in enumerate([(0,.5,.60,.34,.32),(-1.12,-1.55,.39,.32,.26),(.93,-1.77,.45,.36,.31)]):
    block(col,"Carton "+str(i+1),(x,y,dz/2),(dx,dy,dz),carton,.12*i)
    block(col,"Tape "+str(i+1),(x,y,dz+.002),(.047,dy,.004),tape,.12*i)
s["layout_basis"]="Three rack sides, counter on fourth side and open hall beyond supplied by user; video frames and inferred dimensions in fixtures/measurements.json"
s["dimensions_estimated_m"]=[width,depth]
s.world=bpy.data.worlds.new("Hall ambient");s.world.color=(.52,.52,.52)
for pos,energy in [((-3,-4,7),680),((2,3,6),400)]:
    bpy.ops.object.light_add(type="AREA",location=pos)
    light=bpy.context.object;light.data.energy=energy;light.data.shape="DISK";light.data.size=5
    light.rotation_euler=(-Vector(pos)).to_track_quat("-Z","Y").to_euler()
bpy.ops.object.camera_add()
cam=bpy.context.object;s.camera=cam
def view(loc,target,span):
    cam.location=loc;cam.rotation_euler=(Vector(target)-cam.location).to_track_quat("-Z","Y").to_euler()
    cam.data.type="ORTHO";cam.data.ortho_scale=span
s.render.engine="CYCLES";s.cycles.samples=14;s.cycles.use_denoising=True
s.render.resolution_x=1280;s.render.resolution_y=960;s.render.resolution_percentage=100
view((7,-11,8.5),(0,-.6,.35),13.8)
for area in bpy.context.screen.areas:
    if area.type=="VIEW_3D":
        area.spaces.active.region_3d.view_perspective="CAMERA"
        area.spaces.active.shading.color_type="MATERIAL"
s.render.filepath="//service_area.png"
bpy.context.preferences.filepaths.save_version=0
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(out/"service_area.blend"))
bpy.ops.render.render(write_still=True)
cam.location=(0,-1.25,13);cam.rotation_euler=(0,0,0);cam.data.ortho_scale=14.4
s.render.filepath=str(out/"full_area_top.png");bpy.ops.render.render(write_still=True)
