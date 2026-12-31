"""Assemble the phone, the station and the MacBook on one studio set with a light and a dark mood."""

import bpy
import numpy as np
from mathutils import Vector

from render_phone import MODELS, light, use_metal
from station import add_station
from helpers import box, cable, material, path_samples

FILM = MODELS.parent / "film"
MAC_AT = (0.7063, 0.073, 0)


def smooth(value):
    t = np.clip(value, 0, 1)
    return t * t * t * (t * (6 * t - 15) + 10)


def mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


# Each mood sets the backdrop color, the world and the power of every light in watts.
MOODS = {
    "light": dict(floor=(0.80, 0.765, 0.715), rough=0.42, world=(1, 0.97, 0.93), sky=0.44,
                  Overhead=10.5, Window=30, Strip=13, Fill=2.4, Back=27, Kicker=0),
    "dark": dict(floor=(0.040, 0.034, 0.035), rough=0.36, world=(0.75, 0.86, 1), sky=0.012,
                 Overhead=1.0, Window=10, Strip=14, Fill=6.5, Back=36, Kicker=12),
}


def backdrop():
    """A seamless paper sweep: a floor, a wide curve and a wall."""
    radius, wall = 0.9, 1.5
    profile = [(-4.0, 0.0), (wall, 0.0)]
    profile += [(wall + radius * np.sin(a), radius * (1 - np.cos(a))) for a in np.linspace(0, np.pi / 2, 40)[1:]]
    profile += [(wall + radius, 5.0)]
    vertices = [(x, y, z) for y, z in profile for x in (-6, 6)]
    faces = [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(len(profile) - 1)]
    mesh = bpy.data.meshes.new("Backdrop")
    mesh.from_pydata(vertices, [], faces)
    mesh.shade_smooth()
    mat = material("Backdrop", (0.8, 0.8, 0.8), 0, 0.42)
    mat.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.22
    mesh.materials.append(mat)
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("Backdrop", mesh))


def set_mood(scene, a, b="dark", t=0.0):
    """Blend two moods. The house lights fade geometrically, so the change looks even to the eye."""
    a, b = MOODS[a], MOODS[b]
    fade = lambda x, y: (x + 0.02) ** (1 - t) * (y + 0.02) ** t - 0.02
    shader = bpy.data.materials["Backdrop"].node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*(max(0, fade(x, y)) for x, y in zip(a["floor"], b["floor"])), 1)
    shader.inputs["Roughness"].default_value = a["rough"] + (b["rough"] - a["rough"]) * t
    world = scene.world.node_tree.nodes["Background"]
    world.inputs["Color"].default_value = (*mix(a["world"], b["world"], t), 1)
    world.inputs["Strength"].default_value = max(0, fade(a["sky"], b["sky"]))
    for name in ("Overhead", "Window", "Strip", "Fill", "Back", "Kicker"):
        bpy.data.lights[name].energy = max(0, fade(a[name], b[name]))


def lights():
    focus = (0.16, 0.03, 0.04)
    light("Overhead", (0.15, 0.10, 1.45), focus, (1.7, 1.0), 1, (1, 0.985, 0.96))
    light("Window", (-1.15, -0.25, 0.85), focus, (0.8, 1.0), 1, (1, 0.95, 0.89))
    light("Strip", (0.20, 0.80, 0.80), focus, (1.7, 0.16), 1)
    light("Fill", (1.35, -0.8, 0.6), focus, (0.6, 1.0), 1, (0.90, 0.95, 1))
    light("Back", (0.2, 0.9, 1.9), (0.2, 2.3, 0.9), (2.6, 0.8), 1)
    light("Kicker", (1.35, 0.55, 0.42), (0.2, 0.05, 0.05), (0.10, 0.9), 1, (1, 0.52, 0.40))
    for lamp in bpy.data.lights:
        # The wall wash lights the paper. The glossy case must not mirror it.
        bpy.data.objects[lamp.name].visible_glossy = lamp.name != "Back"
    # The edge lights belong on the products. On the floor they leave a bright patch.
    products = bpy.data.collections.new("Products")
    for obj in bpy.context.scene.objects:
        if obj.type in {"MESH", "CURVE"} and obj.name != "Backdrop":
            products.objects.link(obj)
    for name in ("Kicker", "Strip"):
        bpy.data.objects[name].light_linking.receiver_collection = products


def stage_macbook(scene):
    name = "MacBook Pro 14"
    with bpy.data.libraries.load(str(MODELS / "macbook-pro-14.blend")) as (_, data):
        data.collections = [name]
    model = data.collections[0]
    scene.collection.children.link(model)
    model.objects[name].location = MAC_AT
    # An anti-glare coating keeps the picture readable in the bright studio.
    for coated in ("Retina display", "Black glass"):
        shader = bpy.data.materials[coated].node_tree.nodes["Principled BSDF"]
        shader.inputs["Specular IOR Level"].default_value = 0.14
        shader.inputs["Metallic"].default_value = 0
    dark = material("Connector", (0.012, 0.012, 0.014), 0, 0.42)
    box("Cable housing", (540, 142, 8.05), (20, 12, 6.4), 2, dark)
    box("Strain relief", (527, 142, 8.05), (8, 6, 5.2), 2.4, dark)
    box("Station connector", (291.2, 121, 8), (11, 20, 6), 1.4, dark)


def refine_materials():
    red = bpy.data.materials["Red plastic"].node_tree.nodes["Principled BSDF"]
    red.inputs["Base Color"].default_value = (0.29, 0.0048, 0.0056, 1)
    red.inputs["Specular IOR Level"].default_value = 0.42
    keys = bpy.data.materials["Keypad plastic"].node_tree.nodes["Principled BSDF"]
    keys.inputs["Base Color"].default_value = (0.011, 0.0105, 0.010, 1)
    keys.inputs["Specular IOR Level"].default_value = 0.36
    # The textured print bed leaves a sparkling grain on the flat cyan faces.
    for name in ("Fascia", "Base"):
        tree = bpy.data.materials[name].node_tree
        bump = next(n for n in tree.nodes if n.type == "BUMP")
        grain = next(n for n in tree.nodes if n.type == "TEX_NOISE")
        grain.inputs["Scale"].default_value = 1500
        grain.inputs["Detail"].default_value = 3
        bump.inputs["Strength"].default_value = 0.35
        bump.inputs["Distance"].default_value = 0.0001
        tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.34


def assemble():
    bpy.ops.wm.open_mainfile(filepath=str(MODELS / "vef-phone.blend"))
    scene = bpy.context.scene
    add_station(MODELS / "station")
    stage_macbook(scene)
    usb = cable([(291.2, 127, 8), (292, 152, 6), (323, 194, 2.3), (386, 195, 2.3),
                 (454, 149, 2.3), (497, 142, 5), (528, 142, 7.3)])
    refine_materials()
    backdrop()
    scene.world = bpy.data.worlds.new("Studio")
    if not scene.world.node_tree:
        scene.world.use_nodes = True
    lights()
    set_mood(scene, "light")
    lens = bpy.data.cameras.new("Camera")
    lens.clip_start, lens.clip_end = 0.004, 30
    camera = bpy.data.objects.new("Camera", lens)
    scene.collection.objects.link(camera)
    scene.camera = camera
    use_metal(scene)
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_use_gpu = True
    scene.cycles.max_bounces = 6
    scene.cycles.diffuse_bounces = 3
    scene.cycles.glossy_bounces = 3
    scene.cycles.caustics_reflective = scene.cycles.caustics_refractive = False
    scene.cycles.sample_clamp_indirect = 4
    scene.render.use_persistent_data = True
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.render.fps = 24
    return scene, usb

