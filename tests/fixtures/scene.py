# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Create, reopen and render the SoftwareOS P01 scene in a fresh Blender process."""

from pathlib import Path

import bpy
from mathutils import Vector


def finish_mesh(name, color):
    obj = bpy.context.object
    obj.name = name
    material = bpy.data.materials.new(name=name)
    material.diffuse_color = (*color, 1.0)
    if material.node_tree is None:
        material.use_nodes = True
    shader = material.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*color, 1.0)
    shader.inputs["Roughness"].default_value = 0.38
    obj.data.materials.append(material)
    return obj


def aim(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def build():
    """Populate an empty scene after the caller has initialized a fresh context."""
    scene = bpy.context.scene
    scene.name = "SoftwareOS P01"
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (0.14, 0.17, 0.22)

    bpy.ops.mesh.primitive_plane_add(size=40)
    finish_mesh("Floor", (0.055, 0.085, 0.14))
    bpy.ops.mesh.primitive_cube_add(size=1.5, location=(-2, 0, 0.75), rotation=(0, 0, 0.38))
    cube = finish_mesh("Coral cube", (0.85, 0.12, 0.055))
    bevel = cube.modifiers.new("Rounded edges", "BEVEL")
    bevel.width = 0.09
    bevel.segments = 4

    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.95,
                                        location=(0, 0, 0.95))
    sphere = finish_mesh("Teal sphere", (0.015, 0.52, 0.49))
    for face in sphere.data.polygons:
        face.use_smooth = True
    bpy.ops.mesh.primitive_cone_add(vertices=48, radius1=0.9, radius2=0,
                                   depth=2.1, location=(2, 0, 1.05))
    finish_mesh("Gold cone", (0.99, 0.53, 0.035))

    for name, position, power, size in (
        ("Key", (-3, -4, 6), 750, 4),
        ("Fill", (4, 1, 5), 450, 3),
    ):
        bpy.ops.object.light_add(type="AREA", location=position)
        light = bpy.context.object
        light.name = name
        light.data.energy = power
        light.data.size = size
        aim(light, (0, 0, 0.6))

    bpy.ops.object.camera_add(location=(1, -10, 5.5))
    scene.camera = bpy.context.object
    scene.camera.name = "Camera"
    scene.camera.data.type = "ORTHO"
    scene.camera.data.ortho_scale = 7.5
    aim(scene.camera, (0, 0, 0.85))

    scene.frame_set(1)
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 32
    scene.cycles.seed = 42
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 1
    scene.render.resolution_x = 480
    scene.render.resolution_y = 270
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    # Avoid embedding the local workspace path and wall clock in the PNG.
    scene.render.use_stamp_filename = False
    scene.render.use_stamp_date = False
    scene.render.use_stamp_render_time = False
    scene.render.filepath = "//frame.png"


def verify_colors(frame):
    """Check small patches inside each shape in the saved PNG."""
    image = bpy.data.images.load(str(frame))
    if tuple(image.size) != (480, 270) or image.channels != 4:
        raise RuntimeError("Unexpected render dimensions or pixel layout")
    pixels = image.pixels[:]

    def patch(x):
        offsets = [4 * (y * 480 + col) for y in range(130, 140) for col in range(x - 5, x + 5)]
        return tuple(sum(pixels[i + c] for i in offsets) / len(offsets) for c in range(3))

    cube, sphere, cone = patch(112), patch(240), patch(368)
    print("P01 normalized RGB samples", cube, sphere, cone)
    # Check channel separation while allowing small differences between renderers.
    coral = cube[0] > max(cube[1:]) + 0.15
    teal = min(sphere[1:]) > sphere[0] + 0.15 and abs(sphere[1] - sphere[2]) < 0.15
    gold = cone[0] > cone[1] + 0.05 and cone[1] > cone[2] + 0.15
    if not (coral and teal and gold):
        raise RuntimeError("Expected a coral cube, teal sphere and gold cone")


def main():
    if not bpy.app.background:
        raise RuntimeError("Use a fresh background Blender process")
    directory = Path(__file__).resolve().parent
    project = directory / "scene.blend"
    frame = directory / "frame.png"
    if project.exists() or frame.exists():
        raise FileExistsError("Use a fresh output directory")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build()
    bpy.ops.wm.save_as_mainfile(filepath=str(project), relative_remap=False)
    bpy.ops.wm.open_mainfile(filepath=str(project), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    expected = {"Floor", "Coral cube", "Teal sphere", "Gold cone", "Key", "Fill", "Camera"}
    if (set(scene.objects.keys()) != expected or scene.camera.name != "Camera"
            or scene.render.engine != "CYCLES" or scene.cycles.device != "CPU"
            or scene.frame_current != 1 or scene.cycles.samples != 32 or scene.cycles.seed != 42):
        raise RuntimeError("Reopened scene differs from the P01 recipe")
    if "FINISHED" not in bpy.ops.render.render(write_still=True) or not frame.is_file():
        raise RuntimeError("No P01 render")
    verify_colors(frame)
    print("P01 verified seven objects and rendered frame 1")


if __name__ == "__main__":
    main()
