# /// script
# requires-python = "==3.13.*"
# dependencies = ["bpy==5.3.1", "numpy", "scipy", "pillow"]
# ///
"""Render reference images of the products for a video generator.

uv run models/references.py             Render the turnarounds and the film moments.
uv run models/references.py phone 7.0   Render selected objects or moments, in seconds.

Finished images stay. Delete an image to render it again.
"""

import math
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector
from PIL import Image

from film import E, FILM, FPS, Film, set_mood, shot_at, show_screen, use_metal

OUT = FILM.parent / "references"
STATION = ["Hood", "Fascia", "Base", "Button_cap", "LCD_glass", "LCD_bezel", "Station text"]
OBJECTS = {"phone": ["VEF phone"], "station": STATION, "macbook": ["MacBook Pro 14"]}
# Turn of the object and height of the camera, in degrees. The light stays in front.
VIEWS = {"1-front": (0, 14), "2-front-left": (38, 24), "3-left": (90, 14), "4-rear": (180, 18),
         "5-right": (-90, 14), "6-front-right": (-38, 24), "7-top": (0, 80)}
MOMENTS = {"1-keys": 1.2, "2-lifted": 7.0, "3-request": 10.0, "4-build": 24.2, "5-display": 26.3,
           "6-choice": 34.0, "7-press": 36.1, "8-dark-page": 40.8, "9-dark-set": 47.0}


def still(scene, path):
    if path.exists():
        return
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    print("SAVED", path, flush=True)


def turnaround(scene, name):
    roots = [scene.objects[n] for n in OBJECTS[name]]
    parts = {p for r in roots for p in (r, *r.children_recursive)}
    for obj in scene.objects:
        if obj.type in {"MESH", "CURVE"} and obj.name != "Backdrop" and obj not in parts:
            obj.hide_render = True
    for axis in "xyz":
        scene.objects["Handset cord"].data.shape_keys.key_blocks[f"Pull {axis}"].value = 0
    set_mood(scene, "light")
    bpy.context.view_layer.update()
    corners = [p.matrix_world @ Vector(c) for p in parts if p.type in {"MESH", "CURVE"} and not p.hide_render
               for c in p.bound_box]
    low, high = (Vector(f(c[i] for c in corners) for i in range(3)) for f in (min, max))
    middle, place = (low + high) / 2, Vector((0.1, 0, 0))
    start = {r: r.matrix_world.copy() for r in roots}
    camera = scene.camera
    camera.data.lens, camera.data.dof.use_dof = 75, False
    for view, (turn, height) in VIEWS.items():
        move = (Matrix.Translation(place) @ Matrix.Rotation(math.radians(turn), 4, "Z")
                @ Matrix.Translation((-middle.x, -middle.y, 0)))
        for root in roots:
            root.matrix_world = move @ start[root]
        points = [move @ c for c in corners]
        target = Vector((place.x, place.y, middle.z))
        away = Vector((0, -math.cos(math.radians(height)), math.sin(math.radians(height))))
        camera.rotation_euler = (-away).to_track_quat("-Z", "Y").to_euler()
        distance = 0.2
        while True:
            camera.location = target + away * distance
            bpy.context.view_layer.update()
            seen = [world_to_camera_view(scene, camera, p) for p in points]
            if all(p.z > 0 and 0.1 < p.x < 0.9 and 0.1 < p.y < 0.9 for p in seen):
                break
            distance += 0.02
        still(scene, OUT / name / f"{name}-{view}.png")
    sheet(name)


def sheet(name):
    """One image with all sides, for a tool that takes few references."""
    files = sorted((OUT / name).glob("*.png"))
    size = (960, 540)
    page = Image.new("RGB", (size[0] * 2, size[1] * math.ceil(len(files) / 2)), (214, 211, 206))
    for i, file in enumerate(files):
        page.paste(Image.open(file).convert("RGB").resize(size, Image.LANCZOS),
                   (i % 2 * size[0], i // 2 * size[1]))
    page.save(OUT / f"{name}-all-sides.png")


def load():
    bpy.ops.wm.open_mainfile(filepath=str(FILM / "set.blend"))
    scene = bpy.context.scene
    use_metal(scene)
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.render.resolution_percentage = 100
    scene.cycles.samples = 20
    scene.cycles.adaptive_threshold, scene.cycles.adaptive_min_samples = 0.05, 8
    scene.render.use_motion_blur = False
    scene.render.image_settings.file_format = "PNG"
    return scene


def main(names):
    for name in OBJECTS:
        if not names or name in names:
            scene = load()
            show_screen(scene, round(MOMENTS["4-build"] * FPS))
            text = bpy.data.materials["Station text"].node_tree.nodes["Principled BSDF"]
            text.inputs["Emission Strength"].default_value = 0.95
            turnaround(scene, name)
    for name, moment in MOMENTS.items():
        if not names or str(moment) in names:
            scene = load()
            film = Film(scene)
            film.prepare(shot_at(moment))
            scene.frame_set(round(moment * FPS))
            show_screen(scene, round(moment * FPS))
            still(scene, OUT / "moments" / f"moment-{name}.png")


if __name__ == "__main__":
    main(sys.argv[1:])
