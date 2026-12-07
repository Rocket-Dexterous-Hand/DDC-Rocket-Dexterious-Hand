"""Frame every renderable mesh in an orthographic overhead view."""

from math import pi
from mathutils import Vector


def frame_overhead(scene, camera):
    corners = [
        obj.matrix_world @ Vector(corner)
        for obj in scene.objects if obj.type == 'MESH' and not obj.hide_render
        for corner in obj.bound_box
    ]
    if not corners:
        raise ValueError('Cannot frame a scene without visible meshes')
    low = Vector(tuple(min(point[i] for point in corners) for i in range(3)))
    high = Vector(tuple(max(point[i] for point in corners) for i in range(3)))
    size = high - low
    center = (high + low) / 2
    aspect = (scene.render.resolution_x * scene.render.pixel_aspect_x /
              (scene.render.resolution_y * scene.render.pixel_aspect_y))
    rotate = (size.y > size.x) == (aspect >= 1)
    width, height = (size.y, size.x) if rotate else (size.x, size.y)
    camera.location = (center.x, center.y, high.z + max(size.length, 1))
    camera.rotation_euler = (0, 0, pi / 2 if rotate else 0)
    camera.data.type = 'ORTHO'
    camera.data.sensor_fit = 'HORIZONTAL'
    camera.data.ortho_scale = max(width, height * aspect, 0.01) * 1.08
    camera.data.clip_end = max(camera.data.clip_end, camera.location.z - low.z + 1)
