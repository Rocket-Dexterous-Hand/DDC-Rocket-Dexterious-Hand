import os
"""Map rectangular texture atlases to Blender objects in world coordinates."""
import json
from pathlib import Path
import sys
import bpy
from mathutils import Vector

source = Path(sys.argv[sys.argv.index('--')+1]).resolve()
out = Path(os.environ['V2S_OUTPUT']).resolve()
bpy.ops.wm.open_mainfile(filepath=str(source))
scene = bpy.context.scene
textures = json.loads((out/'selection.json').read_text())['textures']
for name, spec in textures.items():
    obj = scene.objects[name]
    u,v = [axis for axis in range(3) if axis != spec['normal_axis']]
    corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    lo = [min(c[i] for c in corners) for i in (u,v)]
    hi = [max(c[i] for c in corners) for i in (u,v)]
    mesh = obj.data
    uv = mesh.uv_layers.new(name='Video surface')
    for loop in mesh.loops:
        pos = obj.matrix_world @ mesh.vertices[loop.vertex_index].co
        uv.data[loop.index].uv = ((pos[u]-lo[0])/(hi[0]-lo[0]),(pos[v]-lo[1])/(hi[1]-lo[1]))
    mat = bpy.data.materials.new(f'{name} video texture')
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    image = nodes.new('ShaderNodeTexImage')
    image.image = bpy.data.images.load(str(out/f'{name}.png'))
    mapping = nodes.new('ShaderNodeUVMap')
    mapping.uv_map = uv.name
    mat.node_tree.links.new(mapping.outputs['UV'],image.inputs['Vector'])
    mat.node_tree.links.new(image.outputs['Color'],nodes['Principled BSDF'].inputs['Base Color'])
    obj.data.materials.clear()
    obj.data.materials.append(mat)
scene.render.filepath = str(out/'room.png')
scene.cycles.samples = 24
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(out/'room.blend'))
bpy.ops.render.render(write_still=True)
