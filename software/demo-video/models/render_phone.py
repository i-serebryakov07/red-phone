# /// script
# requires-python = "==3.13.*"
# dependencies = ["bpy==5.3.1"]
# ///
"""Render studio views of the phone model: uv run render_phone.py [view ...] [--draft]."""

import sys
from pathlib import Path

import bpy
from mathutils import Vector

MODELS = Path(__file__).parent.parent / "build" / "models"
VIEWS = {  # camera position, target (mm), focal length, handset lifted
    "station": ((-180, -855, 425), (87, 22, 42), 64, False),
    "hero": ((-330, -560, 330), (-14, 25, 38), 62, False),
    "side": ((620, -210, 190), (0, 35, 42), 70, False),
    "rear": ((-300, 560, 330), (-10, 45, 40), 66, False),
    "keys": ((-130, -210, 210), (6, 4, 66), 85, False),
    "pickup": ((-400, -640, 330), (-12, 30, 105), 50, True),
    "handset": ((-230, -430, 330), (0, 60, 170), 62, True),
}


def light(name, at, target, size, power, color=(1, 1, 1)):
    lamp = bpy.data.lights.new(name, "AREA")
    lamp.shape, lamp.size, lamp.size_y = "RECTANGLE", size[0], size[1]
    lamp.energy, lamp.color = power, color
    obj = bpy.data.objects.new(name, lamp)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = at
    obj.rotation_euler = (Vector(target) - Vector(at)).to_track_quat("-Z", "Y").to_euler()


def use_metal(scene):
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "METAL"
    prefs.get_devices()
    for device in prefs.devices:
        device.use = device.type == "METAL"
    scene.render.engine, scene.cycles.device = "CYCLES", "GPU"


def studio(view, draft):
    bpy.ops.wm.open_mainfile(filepath=str(MODELS / "vef-phone.blend"))
    scene = bpy.context.scene
    at, target, focal, lifted = VIEWS[view]
    at, target = Vector(at) / 1000, Vector(target) / 1000
    if view == "station":
        from station import add_station

        add_station(MODELS / "station")
    if lifted:
        handset = bpy.data.objects["Handset"]
        handset.location += Vector((0, -0.03, 0.11))
        handset.rotation_euler = (-1.75 if view == "handset" else -0.25, 0.1, 0)
        # The cord follows the handset in the animation. This model holds the cord at rest.
        bpy.data.objects["Handset cord"].hide_render = True
        for side in ("left", "right"):
            bpy.data.objects[f"Hook {side}"].location.z += 0.005

    bpy.ops.mesh.primitive_plane_add(size=8)
    floor = bpy.data.materials.new("Studio floor")
    if not floor.node_tree:
        floor.use_nodes = True
    node = floor.node_tree.nodes["Principled BSDF"]
    node.inputs["Base Color"].default_value = (0.012, 0.012, 0.014, 1)
    node.inputs["Roughness"].default_value = 0.32
    bpy.context.object.data.materials.append(floor)
    scene.world = bpy.data.worlds.new("Studio")
    if not scene.world.node_tree:
        scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.012, 0.013, 0.016, 1)
    turn = -1 if view == "rear" else 1
    light("Key", (-0.75, -0.35 * turn, 0.95), (0, 0.03, 0.04), (0.7, 0.5), 17, (1, 0.95, 0.89))
    light("Top strip", (0.15, 0.55 * turn, 0.8), (0, 0.05, 0.05), (1.3, 0.22), 13)
    light("Fill", (0.95, -0.6 * turn, 0.5), (0, 0, 0.05), (0.5, 0.9), 5, (0.86, 0.92, 1))

    lens = bpy.data.cameras.new("Camera")
    lens.lens, lens.clip_start = focal, 0.01
    lens.dof.use_dof, lens.dof.focus_distance, lens.dof.aperture_fstop = True, (target - at).length - 0.03, 32
    camera = bpy.data.objects.new("Camera", lens)
    scene.collection.objects.link(camera)
    camera.location, camera.rotation_euler = at, (target - at).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera

    use_metal(scene)
    scene.cycles.samples, scene.cycles.use_denoising = (40 if draft else 64), True
    scene.view_settings.view_transform = "AgX"
    scene.render.resolution_x, scene.render.resolution_y = (1120, 630) if draft else (1920, 1080)
    return scene


def render(view, draft):
    scene = studio(view, draft)
    scene.render.filepath = str(MODELS / f"phone-{view}.png")
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    names = [a for a in sys.argv[1:] if not a.startswith("--")] or [name for name in VIEWS if name != "station"]
    for name in names:
        render(name, "--draft" in sys.argv)
