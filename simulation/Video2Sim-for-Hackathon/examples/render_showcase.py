"""Render the three presentation views of the supplied competition scene."""
import argparse
import sys
from pathlib import Path

import bpy

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('output', type=Path)
args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
output = args.output.resolve()
output.mkdir(parents=True, exist_ok=True)
scene = bpy.context.scene
for camera, name, width, height in [
    ('联合场地 / 全景', 'overview', 1200, 1400),
    ('联合场地 / 俯视', 'overhead', 1200, 1400),
    ('服务台看向展亭门', 'counter_to_door', 1200, 750),
]:
    scene.camera = scene.objects[camera]
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.filepath = str(output / (name + '.png'))
    bpy.ops.render.render(write_still=True)
