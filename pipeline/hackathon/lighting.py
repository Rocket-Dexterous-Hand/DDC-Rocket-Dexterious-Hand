"""Mirrored lighting gantries based on 灯光架.jpg; +X faces the stage."""
import math

import bpy
from mathutils import Vector


def gantries(scene,floor,aisle,z,material,corners,extent):
    floor_points=corners(floor)
    x0=extent[0]+.25
    x1=extent[1]-.25
    bays=max(2,round((x1-x0)/.54))
    offset=max(abs(floor_points[:,1]-aisle))+.38
    # Side strips support the feet outside the reconstructed booth and table banks.
    floor.dimensions.y=2*(offset+.32)
    floor.location.y=aisle
    steel=material('Truss / graphite',(.044,.048,.058))
    steel.node_tree.nodes['Principled BSDF'].inputs['Metallic'].default_value=.66
    ink=material('Fixture / black',(.017,.019,.024))
    diode=material('Fixture / blue LED',(.012,.034,.65))
    shader=diode.node_tree.nodes['Principled BSDF']
    shader.inputs['Emission Color'].default_value=(.012,.052,1,1)
    shader.inputs['Emission Strength'].default_value=3
    h=z+4.35
    for label,sign in [('Left',1),('Right',-1)]:
        y=aisle+sign*offset
        group=bpy.data.collections.new('Lighting / '+label)
        scene.collection.children.link(group)
        verts=[]; faces=[]; slots=[]
        def tube(a,b,r,slot=0,sides=8):
            a,b=Vector(a),Vector(b)
            axis=(b-a).normalized()
            u=axis.orthogonal().normalized()*r
            v=axis.cross(u)
            start=len(verts)
            for end in (a,b):
                for i in range(sides):
                    angle=math.tau*i/sides
                    verts.append(tuple(end+u*math.cos(angle)+v*math.sin(angle)))
            for i in range(sides):
                j=(i+1)%sides
                faces.append(tuple(start+k for k in (i,j,sides+j,sides+i)))
            faces.extend([tuple(start+i for i in reversed(range(sides))),
                          tuple(start+sides+i for i in range(sides))])
            slots.extend([slot]*(sides+2))
        def box(cx,cy,cz,sx,sy,sz):
            start=len(verts)
            verts.extend((cx+i*sx/2,cy+j*sy/2,cz+k*sz/2)
                         for k in (-1,1) for j in (-1,1) for i in (-1,1))
            for quad in [(0,2,3,1),(4,5,7,6),(0,1,5,4),(2,6,7,3),(0,4,6,2),(1,3,7,5)]:
                faces.append(tuple(start+i for i in quad)); slots.append(1)
        for x in (x0,x1):
            box(x,y,z+.045,.50,.48,.09)
            box(x,y,(h+z)/2,.31,.32,h-z)
        for yy in (y-.16,y+.16):
            for zz in (h,h+.35):
                tube((x0,yy,zz),(x1,yy,zz),.035)
            for n in range(bays):
                a=x0+(x1-x0)*n/bays
                b=a+(x1-x0)/bays
                tube((a,yy,h+.35*(n%2)),(b,yy,h+.35*((n+1)%2)),.022)
                tube((a,yy,h),(a,yy,h+.35),.019)
        for n in range(bays+1):
            x=x0+(x1-x0)*n/bays
            tube((x,y-.16,h+.35),(x,y+.16,h+.35),.021)
        for n in range(5):
            x=x0+(x1-x0)*(.09+.205*n)
            tube((x,y,h),(x,y,h-.18),.028,1)
            axis=Vector((0,-sign,-.48)).normalized()
            tip=Vector((x,y,h-.31))+axis*.15
            tube(tip-axis*.27,tip,.175,1,24)
            tube(tip,tip+axis*.013,.15,2,24)
            # Lens cluster and a real inward-pointing light.
            across=Vector((1,0,0));up=axis.cross(across)
            for j in range(7):
                rel=Vector((0,0,0)) if j==6 else .086*(across*math.cos(j*math.tau/6)+up*math.sin(j*math.tau/6))
                center=tip+axis*.015+rel
                tube(center,center+axis*.012,.026,2,12)
            light=bpy.data.lights.new(label+' blue wash','SPOT')
            light.color=(.078,.16,1);light.energy=100;light.spot_size=1.0;light.spot_blend=.55
            obj=bpy.data.objects.new(light.name,light);group.objects.link(obj)
            obj.location=tip+axis*.04;obj.rotation_euler=axis.to_track_quat('-Z','Y').to_euler()
        for n in range(3):
            x=x0+(x1-x0)*(.52+n*.17)
            box(x,y,h+.42,.31,.23,.12)
            box(x,y,h+.62,.22,.23,.30)
        mesh=bpy.data.meshes.new(label+' gantry');mesh.from_pydata(verts,[],faces);mesh.update()
        obj=bpy.data.objects.new(label+' lighting gantry',mesh);group.objects.link(obj)
        for mat in (steel,ink,diode): mesh.materials.append(mat)
        mesh.polygons.foreach_set('material_index',slots)
    return dict(reference='灯光架.jpg',axis='X',rows=[2,3],overall_span_m=extent[1]-extent[0],x_range_m=[float(x0),float(x1)],
                y_centers_m=[float(aisle+offset),float(aisle-offset)],beam_bottom_m=4.35,
                hanging_blue_lights_per_side=5,top_fixtures_per_side=3)
