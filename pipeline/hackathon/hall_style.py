"""Video-derived materials, main-stage geometry and cameras for the main hall."""
import math
import bpy
import numpy as np
from mathutils import Vector


def surface(folder, profile, key, roughness, scale):
    mat=bpy.data.materials.new('Video / '+key)
    mat.use_nodes=True
    nodes=mat.node_tree.nodes
    link=mat.node_tree.links.new
    shader=nodes.get('Principled BSDF')
    shader.inputs['Roughness'].default_value=roughness
    image=nodes.new('ShaderNodeTexImage')
    image.image=bpy.data.images.load(str(folder/(key+'.png')),check_existing=True)
    coords=nodes.new('ShaderNodeTexCoord')
    if key=='led':
        separate=nodes.new('ShaderNodeSeparateXYZ')
        link(coords.outputs['Generated'],separate.inputs[0])
        flip=nodes.new('ShaderNodeMath')
        flip.operation='SUBTRACT'
        flip.inputs[0].default_value=1
        link(separate.outputs['Y'],flip.inputs[1])
        uv=nodes.new('ShaderNodeCombineXYZ')
        link(flip.outputs[0],uv.inputs['X'])
        link(separate.outputs['Z'],uv.inputs['Y'])
        link(uv.outputs[0],image.inputs[0])
        link(image.outputs['Color'],shader.inputs['Emission Color'])
        shader.inputs['Emission Strength'].default_value=.8
    else:
        mapping=nodes.new('ShaderNodeVectorMath')
        mapping.operation='SCALE'
        mapping.inputs['Scale'].default_value=scale
        link(coords.outputs['Object'],mapping.inputs[0])
        image.projection='BOX'
        link(mapping.outputs[0],image.inputs[0])
    link(image.outputs['Color'],shader.inputs['Base Color'])
    if 'frame' in profile[key]:
        mat['video_frame']=profile[key]['frame']
    else:
        mat['source_photo']=profile[key]['reference']
    return mat


def assign(obj, mat):
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def add_block(name,center,size,mat):
    bpy.ops.mesh.primitive_cube_add(size=1, location=center)
    obj=bpy.context.object
    obj.name=name
    obj.dimensions=size
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    assign(obj,mat)
    return obj


def corners(obj):
    return np.array([list(obj.matrix_world@Vector(c)) for c in obj.bound_box])


def architecture(s, floor, profile, mats, z, aisle, work, style_dir):
    from booth import booth
    width,depth,height=[profile['stage'][key] for key in ('width_m','depth_m','height_m')]
    front=work[2]+.8
    rear=front+depth
    y=aisle
    # The inferred wall sits directly between the left lighting gantry and its tables.
    bpy.data.objects.remove(s.objects['wall_19'],do_unlink=True)
    bpy.data.objects.remove(s.objects['wall_14'],do_unlink=True)  # Replaced by the full stage back wall.
    # Extend the floor only at the stage end and retain the original rear edge.
    pts=corners(floor)
    extra=max(0,rear+.6-pts[:,0].max())
    floor.dimensions.x+=extra
    floor.location.x+=extra/2
    assign(floor,mats['floor_finish'])
    booth_spec=booth(s,z,style_dir,add_block,corners)
    add_block('Stage / platform',((front+rear)/2,y,z+height/2),(depth,width,height),mats['stage_fascia'])
    screen_w=width*.94
    screen_h=screen_w*96/267
    add_block('Stage / LED',(rear-.09,y,z+height+.12+screen_h/2),(.12,screen_w,screen_h),mats['led'])
    work_area=(work[2]-work[0])*(work[3]-work[1])
    return dict(booth=booth_spec,stage_width_m=width,stage_depth_m=depth,stage_area_m2=width*depth,
                workspace_bounds_xy=work,workspace_area_m2=work_area,stage_to_workspace=width*depth/work_area,
                room_position='rear right when facing stage',stage_center=[(rear+front)/2,y,z+height])


def hall_walls(floor, z, panel, strip):
    pts=corners(floor)
    x0,y0=pts.min(0)[:2]
    x1,y1=pts.max(0)[:2]
    mid_x,mid_y=(x0+x1)/2,(y0+y1)/2
    h,t=6.65,.14
    levels=(3.40,4.95,6.28)
    add_block('wall_stage_back',(x1+t/2,mid_y,z+h/2),(t,y1-y0+2*t,h),panel)
    for name,y,sign in [('left',y1,1),('right',y0,-1)]:
        add_block('wall_gantry_'+name,(mid_x,y+sign*t/2,z+h/2),(x1-x0,t,h),panel)
        for level in levels:
            add_block('Wall light / '+name,(mid_x,y-sign*.008,z+level),(x1-x0,.016,.032),strip)
    for level in levels:
        add_block('Wall light / stage',(x1-.008,mid_y,z+level),(.016,y1-y0,.032),strip)
    return dict(reference='墙壁采样.jpg',height_m=h,thickness_m=t,strip_heights_m=levels,
                inner_x_stage=float(x1),inner_y_sides=[float(y0),float(y1)])


def overview_camera(s,name,direction,points):
    cam_data=bpy.data.cameras.new(name)
    cam=bpy.data.objects.new(name,cam_data)
    s.collection.objects.link(cam)
    # World +X points toward the stage; world -Y is audience right.
    direction=Vector(direction).normalized()
    rotation=direction.to_track_quat('Z','Y') if abs(direction.z)<.999 else None
    if rotation:
        cam.rotation_euler=rotation.to_euler()
    else:
        cam.rotation_euler=(0,0,-math.pi/2)
    basis=np.array(cam.rotation_euler.to_matrix())
    local=points@basis
    lo,hi=local.min(0),local.max(0)
    center=basis@((lo+hi)/2)
    cam.location=Vector(center)+direction*max(hi-lo)*2
    cam_data.type='ORTHO'
    cam_data.sensor_fit='HORIZONTAL'
    aspect=s.render.resolution_x/s.render.resolution_y
    cam_data.ortho_scale=max(hi[0]-lo[0],(hi[1]-lo[1])*aspect)*1.06
    return cam
