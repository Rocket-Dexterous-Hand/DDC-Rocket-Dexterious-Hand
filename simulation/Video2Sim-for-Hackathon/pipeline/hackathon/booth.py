"""Build the reference exhibition booth inside the recovered room footprint."""
import bpy
from mathutils import Vector


def booth(scene, z, folder, block, corners):
    back=corners(scene.objects['wall_0'])
    length=corners(scene.objects['wall_1'])
    x0,x1=back[:,0].min(),corners(scene.objects['wall_4'])[:,0].mean()
    y0,y1=length[:,1].min(),length[:,1].max()
    for i in (0,1,2,3,4,8,9,11):
        bpy.data.objects.remove(scene.objects[f'wall_{i}'],do_unlink=True)
    def color(name,rgb):
        m=bpy.data.materials.new(name)
        m.diffuse_color=(*rgb,1)
        m.use_nodes=True
        m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value=(*rgb,1)
        return m
    blue=color('展亭 / 封边',(.028,.027,.26))
    roof=color('展亭 / 顶板',(.08,.085,.22))
    door=color('展亭 / 灰紫门板',(.34,.33,.48))
    trim=color('展亭 / 浅色门框',(.70,.71,.76))
    metal=color('展亭 / 拉手',(.24,.24,.27))
    mats={}
    for face in ('front','side'):
        m=color('展亭 / '+face,(.04,.035,.4))
        img=m.node_tree.nodes.new('ShaderNodeTexImage')
        img.image=bpy.data.images.load(str(folder/f'booth_{face}.png'),check_existing=True)
        img.extension='EXTEND'
        m.node_tree.links.new(img.outputs['Color'],m.node_tree.nodes['Principled BSDF'].inputs['Base Color'])
        mats[face]=m
    h=2.66; thick=.085; center=(x0+x1)/2
    bay=x1-(x1-x0)*.40; w=.88; dh=2.10
    def wall(name,center,size,face):
        obj=block('Room / '+name,center,size,blue)
        obj.data.materials.append(mats[face])
        uv=obj.data.uv_layers.active or obj.data.uv_layers.new()
        for poly in obj.data.polygons:
            if (face=='front' and abs(poly.normal.y)>.99) or (face=='side' and abs(poly.normal.x)>.99):
                poly.material_index=1
                for idx in poly.loop_indices:
                    v=obj.matrix_world@obj.data.vertices[obj.data.loops[idx].vertex_index].co
                    u=(x1-v.x)/(x1-x0) if face=='front' else (y1-v.y)/(y1-y0)
                    if (face=='front' and poly.normal.y<0) or (face=='side' and poly.normal.x>0):
                        u=1-u
                    uv.data[idx].uv=(u,(v.z-z)/h)
        return obj
    for a,b in [(x0,bay-w/2),(bay+w/2,x1)]:
        wall('front panel',((a+b)/2,y1,z+h/2),(b-a,thick,h),'front')
    wall('lintel',(bay,y1,z+(dh+h)/2),(w,thick,h-dh),'front')
    for x in (x0,x1):
        wall('side panel',(x,(y0+y1)/2,z+h/2),(thick,y1-y0,h),'side')
    wall('rear panel',(center,y0,z+h/2),(x1-x0,thick,h),'front')
    block('Room / flat top',(center,(y0+y1)/2,z+h-.035),(x1-x0,y1-y0,.07),roof)
    block('Room / recessed door',(bay,y1-.066,z+dh/2),(w-.052,.045,dh-.018),door)
    for x in (bay-w/2+.014,bay+w/2-.014):
        block('Room / jamb',(x,y1+.008,z+dh/2),(.028,.09,dh),trim)
    block('Room / door head',(bay,y1+.008,z+dh-.015),(w,.09,.03),trim)
    block('Room / lever',(bay-w*.33,y1-.001,z+1.02),(.105,.052,.018),metal)
    return dict(reference='房间贴图.jpg',width_m=float(x1-x0),length_m=float(y1-y0),height_m=h,
                door_width_m=w,door_height_m=dh)
