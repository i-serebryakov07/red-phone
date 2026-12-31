# /// script
# requires-python = "==3.13.*"
# dependencies = ["bpy==5.3.1", "numpy", "scipy", "pillow"]
# ///
"""Render the film shot by shot.

uv run models/film.py --set              Build the studio set from the models.
uv run models/film.py [shot ...]         Render shots at full quality. Finished frames stay.
uv run models/film.py --draft [shot ...] Render every second frame small, for a check of the movement.
uv run models/film.py --still 5.5 28     Render single moments, in seconds.
uv run models/film.py --photos           Render the two photographs for the page on the screen.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from PIL import Image
from scipy.interpolate import PchipInterpolator

from film_set import FILM, assemble, path_samples, set_mood, smooth, use_metal

TIME = json.loads((Path(__file__).parent.parent / "timeline.json").read_text())
FPS, SHOTS, E = TIME["fps"], TIME["shots"], TIME["events"]
MAC = ("MacBook Pro 14", "USB lead", "Cable housing", "Strain relief", "Station connector")
KEY2 = (-0.0104, 0.0298, 0.0775)

# Each camera key: position in the shot from 0 to 1, camera, target, focal length, focus point.
# The last two items of a shot are the f-number and the ease: 0 moves evenly, 1 starts and stops softly.
CAMERAS = {
    "01-keys": ([(0, (-0.125, -0.165, 0.118), (-0.022, 0.000, 0.066), 85, (-0.030, -0.026, 0.069)),
                 (1, (-0.020, -0.172, 0.126), (0.010, 0.016, 0.070), 85, (-0.008, 0.030, 0.077))], 3.2, 0.2),
    "02-cord": ([(0, (-0.330, -0.230, 0.075), (-0.150, -0.030, 0.022), 70, (-0.150, -0.050, 0.014)),
                 (1, (-0.315, -0.120, 0.150), (-0.105, 0.070, 0.082), 70, (-0.118, 0.066, 0.075))], 4, 0.35),
    "03-lift": ([(0, (-0.400, -1.190, 0.330), (0.092, 0.030, 0.082), 70, (0, 0, 0.08)),
                 (1, (-0.270, -1.120, 0.370), (0.092, 0.030, 0.100), 70, (0, 0, 0.12))], 8, 0.25),
    "04-request": ([(0, (-0.330, -0.420, 0.150), (-0.004, 0.034, 0.172), 58, (-0.060, 0.030, 0.180)),
                    (1, (-0.150, -0.330, 0.140), (-0.022, 0.034, 0.170), 58, (-0.066, 0.020, 0.180))], 5.6, 0.3),
    "05-hangup": ([(0, (-0.300, -0.250, 0.125), (-0.045, 0.070, 0.088), 72, (-0.066, 0.052, 0.070)),
                   (1, (-0.280, -0.262, 0.118), (-0.045, 0.070, 0.080), 72, (-0.066, 0.052, 0.070))], 4.5, 0),
    "06-line": ([(0, (-0.235, 0.375, 0.062), (0.020, 0.185, 0.026), 36, (-0.050, 0.190, 0.01)),
                 (0.5, (-0.110, 0.385, 0.066), (0.150, 0.180, 0.026), 36, (0.080, 0.210, 0.01)),
                 (1, (0.030, 0.360, 0.074), (0.235, 0.125, 0.030), 38, (0.220, 0.140, 0.02))], 3.5, 0.2),
    "07-usb": ([(0, (0.340, -0.090, 0.060), (0.380, 0.170, 0.020), 40, (0.370, 0.180, 0.01)),
                (1, (0.455, -0.120, 0.066), (0.545, 0.120, 0.030), 46, (0.545, 0.130, 0.012))], 3.5, 0.3),
    "08-mac": ([(0, (0.585, -0.130, 0.062), (0.690, 0.170, 0.050), 38, (0.660, 0.110, 0.02)),
                (0.55, (0.632, -0.360, 0.150), (0.702, 0.190, 0.106), 42, (0.700, 0.200, 0.10)),
                (1, (0.655, -0.415, 0.172), (0.706, 0.200, 0.112), 45, (0.706, 0.205, 0.11))], 5.6, 0.2),
    "09-build": ([(0, (0.620, -0.340, 0.150), (0.702, 0.202, 0.1205), 56, (0.700, 0.205, 0.11)),
                  (1, (0.690, -0.325, 0.146), (0.706, 0.202, 0.1205), 56, (0.706, 0.205, 0.11))], 8, 0.15),
    "10-display": ([(0, (0.420, -0.270, 0.092), (0.190, 0.010, 0.046), 52, (0.235, -0.010, 0.034)),
                    (1, (0.365, -0.295, 0.086), (0.186, 0.010, 0.046), 52, (0.235, -0.010, 0.034))], 2.8, 0.1),
    "11-ring": ([(0, (-0.100, -0.700, 0.085), (0.052, 0.030, 0.082), 55, (0, 0.02, 0.09)),
                 (1, (-0.040, -0.620, 0.100), (0.052, 0.030, 0.118), 55, (0, 0.02, 0.12))], 5.6, 0.2),
    "12-earpiece": ([(0, (0.200, -0.300, 0.130), (0.040, 0.030, 0.178), 62, (0.078, 0.010, 0.178)),
                     (1, (0.130, -0.290, 0.128), (0.042, 0.030, 0.178), 62, (0.078, 0.010, 0.178))], 4, 0.1),
    "13-choice": ([(0, (0.775, -0.350, 0.152), (0.708, 0.202, 0.1205), 56, (0.706, 0.205, 0.11)),
                   (1, (0.722, -0.335, 0.146), (0.706, 0.202, 0.1205), 56, (0.706, 0.205, 0.11))], 8, 0.15),
    "14-press": ([(0, (-0.075, -0.135, 0.150), (-0.004, 0.026, 0.074), 80, KEY2),
                  (1, (-0.045, -0.118, 0.142), (-0.006, 0.027, 0.074), 80, KEY2)], 5, 0.2),
    "15-dark": ([(0, (0.400, -0.600, 0.235), (0.690, 0.120, 0.052), 40, (0.700, 0.200, 0.10)),
                 (1, (0.575, -0.560, 0.200), (0.704, 0.140, 0.058), 41, (0.706, 0.205, 0.11))], 5.6, 0.3),
    "16-cradle": ([(0, (-0.190, -0.440, 0.118), (0.000, 0.060, 0.094), 66, (-0.02, 0.05, 0.09)),
                   (1, (-0.150, -0.445, 0.112), (0.000, 0.060, 0.080), 66, (-0.02, 0.05, 0.08))], 5, 0.1),
    "17-title": ([(0, (-0.120, -1.360, 0.330), (0.262, 0.030, 0.052), 55, (0.05, 0, 0.06)),
                  (1, (-0.075, -1.300, 0.320), (0.262, 0.030, 0.052), 55, (0.05, 0, 0.06))], 8, 0),
}


def shot_at(t):
    return next(name for name, (a, b) in SHOTS.items() if a <= t < b)


def eased(u, soft):
    return u + (smooth(u) - u) * soft


def key(owner, path, value, frame, index=-1):
    target = owner
    if "." in path:
        head, path = path.rsplit(".", 1)
        target = owner.path_resolve(head)
    if index < 0:
        setattr(target, path, value)
    else:
        getattr(target, path)[index] = value
    target.keyframe_insert(path, index=index, frame=frame)


def handset_state(t):
    """Return the lift and the turn of the handset."""
    up = smooth((t - E["lift"]) / 1.75) - smooth((t - (E["land"] - 1.15)) / 1.15)
    turn = smooth((t - E["lift"] - 0.9) / 2.4) - smooth((t - (E["land"] - 1.6)) / 1.3)
    up += smooth((t - E["answer"]) / 1.15) - smooth((t - (E["land2"] - 1.3)) / 1.3)
    turn += smooth((t - E["answer"] - 0.35) / 1.3) - smooth((t - (E["land2"] - 1.9)) / 1.4)
    return up, turn * 0.86


def ringing(t):
    return any(a <= t < b for a, b in E["rings"])


def mood_at(t):
    a, b = E["dark"]
    return float(smooth((t - a) / (b - a)))


class Film:
    def __init__(self, scene):
        self.scene = scene
        get = scene.objects.get
        self.camera = scene.camera
        self.handset = get("Handset")
        self.rest = Vector(self.handset["rest"])
        self.hooks = [get("Hook left"), get("Hook right")]
        self.cord = get("Handset cord").data.shape_keys.key_blocks
        self.anchor = Vector(get("Handset cord")["anchor"])
        self.key2 = get("Key 2")
        self.signal = bpy.data.materials["Signal jacket"].node_tree.nodes["Head"].outputs[0]
        self.glow = get("Signal glow")
        self.route = np.array([v.co[:] for v in bpy.data.meshes["Route"].vertices])
        self.far = np.r_[0, np.cumsum(np.linalg.norm(np.diff(self.route, axis=0), axis=1))]

    def pose_handset(self, t, frame):
        lift, turn = handset_state(t)
        shake = 0.0016 * np.sin(t * 2 * np.pi * 17.3) if ringing(t) else 0
        # A slow drift keeps the raised handset alive.
        drift = lift * np.array([np.sin(t * 1.1), np.sin(t * 0.83 + 1), np.sin(t * 1.37 + 2)])
        spot = self.rest + Vector((-0.014 * lift + 0.0012 * drift[0], -0.037 * lift**2 + 0.001 * drift[1],
                                   0.111 * lift + 0.0016 * drift[2] + abs(shake) * 0.12))
        turned = (-0.42 * lift**2 - 0.94 * turn + 0.010 * drift[1], 0.105 * lift + shake + 0.008 * drift[2],
                  0.05 * lift + 0.012 * drift[0])
        key(self.handset, "location", spot, frame)
        key(self.handset, "rotation_euler", turned, frame)
        end = spot + self.handset.rotation_euler.to_matrix() @ (self.anchor - self.rest)
        for axis, value in zip("xyz", end - self.anchor):
            key(self.cord[f"Pull {axis}"], "value", value / 0.1, frame)
        height = 0.053 + 0.005 * min(1, lift * 22)
        for hook in self.hooks:
            key(hook, "location", height, frame, 2)

    def pose_key(self, t, frame):
        down = smooth((t - E["press"] + 0.12) / 0.14) - smooth((t - E["release"]) / 0.16)
        key(self.key2, "location", self.key2["rest"] - 0.0021 * float(down), frame, 2)

    def pose_signal(self, t, frame):
        a, b = E["pulse"]
        u = np.clip((t - a) / (b - a), 0, 1)
        head = float(self.far[-1] * (0.02 + 1.06 * eased(u, 0.25))) if a <= t <= b + 0.4 else -1.0
        key(self.signal, "default_value", head, frame)
        spot = [float(np.interp(head - 0.012, self.far, axis)) for axis in self.route.T]
        inside = 0.167 < spot[0] < 0.296 and spot[1] < 0.112
        ends = min(1, max(0, (self.far[-1] + 0.03 - head) / 0.03)) if head > 0 else 0
        key(self.glow, "location", (spot[0], spot[1], spot[2] + 0.006), frame)
        key(self.glow.data, "energy", 0 if inside else 0.42 * ends, frame)

    def pose_mood(self, t, frame):
        scene = self.scene
        set_mood(scene, "light", "dark", mood_at(t))
        shader = bpy.data.materials["Backdrop"].node_tree.nodes["Principled BSDF"]
        world = scene.world.node_tree.nodes["Background"]
        for node, names in ((shader, ("Base Color", "Roughness")), (world, ("Color", "Strength"))):
            for name in names:
                node.inputs[name].keyframe_insert("default_value", frame=frame)
        # The studio dims while the signal travels, so the red light reads on the pale paper.
        dim = 0.42 if E["pulse"][0] <= t < SHOTS["08-mac"][0] else 1
        world.inputs["Strength"].default_value *= dim
        world.inputs["Strength"].keyframe_insert("default_value", frame=frame)
        for name in ("Overhead", "Window", "Strip", "Fill", "Back", "Kicker"):
            bpy.data.lights[name].energy *= dim
            bpy.data.lights[name].keyframe_insert("energy", frame=frame)
        lcd = bpy.data.materials["Station text"].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"]
        on = E["display"] <= t < E["land2"]
        key(lcd, "default_value", 0.95 if on else 0.0, frame)

    def pose_camera(self, name, t, frame):
        keys, fstop, soft = CAMERAS[name]
        start, end = SHOTS[name]
        u = (t - start) / (end - start)
        at = [k[0] for k in keys]

        def value(i):
            values = np.array([k[i] for k in keys], float)
            if len(keys) == 2:
                return values[0] + (values[1] - values[0]) * (u if soft == 0 or not 0 <= u <= 1 else eased(u, soft))
            return PchipInterpolator(at, values, extrapolate=True)(u if not 0 <= u <= 1 else eased(u, soft))

        place, target = Vector(value(1)), Vector(value(2))
        key(self.camera, "location", place, frame)
        turned = (target - place).to_track_quat("-Z", "Y").to_euler("XYZ", self.camera.rotation_euler)
        key(self.camera, "rotation_euler", turned, frame)
        key(self.camera.data, "lens", float(value(3)), frame)
        key(self.camera.data, "dof.focus_distance", float((Vector(value(4)) - place).length), frame)
        self.camera.data.dof.use_dof = True
        self.camera.data.dof.aperture_fstop = fstop
        self.camera.data.dof.aperture_blades = 9

    def prepare(self, name):
        """Write a key for every frame. The renderer then gets true motion blur."""
        start, end = (round(t * FPS) for t in SHOTS[name])
        for action in list(bpy.data.actions):
            bpy.data.actions.remove(action)
        for frame in range(start - 1, end + 1):
            t = frame / FPS
            self.pose_handset(t, frame)
            self.pose_key(t, frame)
            self.pose_signal(t, frame)
            self.pose_mood(t, frame)
            self.pose_camera(name, t, frame)
        show = name[:2] in {"06", "07", "08", "09", "13", "15"}
        for item in MAC:
            for obj in [self.scene.objects[item], *self.scene.objects[item].children_recursive]:
                obj.hide_render = not show
        return range(start, end)


def tube(name, path, radius, offset, mat, sides=14):
    """A cable mesh that knows the distance from the start of the line."""
    path = np.array(path, float)
    keep = np.r_[True, np.linalg.norm(np.diff(path, axis=0), axis=1) > 1e-6]
    path = path[keep]
    along = np.gradient(path, axis=0)
    along /= np.linalg.norm(along, axis=1)[:, None]
    normal, frames = np.cross(along[0], (0.3, 0.2, 1)), []
    for direction in along:
        normal = normal - direction * (normal @ direction)
        normal /= np.linalg.norm(normal)
        frames.append(normal)
    frames = np.array(frames)
    other = np.cross(along, frames)
    angle = np.arange(sides) * 2 * np.pi / sides
    points = (path[:, None] + radius * (frames[:, None] * np.cos(angle)[None, :, None]
                                        + other[:, None] * np.sin(angle)[None, :, None])).reshape(-1, 3)
    faces = [(i * sides + k, i * sides + (k + 1) % sides, (i + 1) * sides + (k + 1) % sides, (i + 1) * sides + k)
             for i in range(len(path) - 1) for k in range(sides)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points.tolist(), [], faces)
    mesh.shade_smooth()
    far = offset + np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    mesh.attributes.new("far", "FLOAT", "POINT").data.foreach_set("value", np.repeat(far, sides).astype(np.float32))
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def signal_material():
    """A black jacket. The light behind the signal head fades along the cable."""
    mat = bpy.data.materials.new("Signal jacket")
    if not mat.node_tree:
        mat.use_nodes = True
    tree = mat.node_tree
    shader = tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (0.012, 0.012, 0.014, 1)
    shader.inputs["Roughness"].default_value = 0.4
    head = tree.nodes.new("ShaderNodeValue")
    head.name = "Head"
    far = tree.nodes.new("ShaderNodeAttribute")
    far.attribute_name = "far"

    def math(op, a, b):
        node = tree.nodes.new("ShaderNodeMath")
        node.operation = op
        for socket, value in zip(node.inputs, (a, b)):
            if hasattr(value, "links"):
                tree.links.new(value, socket)
            else:
                socket.default_value = value
        return node.outputs[0]

    behind = math("SUBTRACT", head.outputs[0], far.outputs["Fac"])
    tail = math("EXPONENT", math("DIVIDE", math("MULTIPLY", math("MAXIMUM", behind, 0.0), -1.0), 0.030), 0)
    front = math("MINIMUM", math("MAXIMUM", math("DIVIDE", math("ADD", behind, 0.004), 0.008), 0.0), 1.0)
    tree.links.new(math("MULTIPLY", math("MULTIPLY", tail, front), 16.0), shader.inputs["Emission Strength"])
    shader.inputs["Emission Color"].default_value = (1, 0.035, 0.012, 1)
    return mat


# The HD44780 display draws each character with 5 x 8 dots.
GLYPHS = {
    "C": "0E 11 10 10 10 11 0E", "l": "0C 04 04 04 04 04 0E", "a": "00 00 0E 01 0F 11 0F", "R": "1E 11 11 1E 14 12 11", "P": "1E 11 11 1E 10 10 10",
    "o": "00 00 0E 11 11 11 0E", "d": "01 01 0D 13 11 11 0F", "e": "00 00 0E 11 1F 10 0E",
    "x": "00 00 11 0A 04 0A 11", "q": "00 00 0D 13 0F 01 01", "u": "00 00 11 11 11 13 0D",
    "s": "00 00 0E 10 0E 01 1E", "t": "08 08 1C 08 08 09 06", "i": "04 00 0C 04 04 04 0E",
    "n": "00 00 16 19 11 11 11", "h": "10 10 16 19 11 11 11", " ": "00 00 00 00 00 00 00",
}


def station_text():
    dot, gap, cell = 9, 1, (62, 96)
    image = np.zeros((2 * cell[1] + 60, 16 * cell[0] + 70, 3), np.uint8)
    image[:] = (14, 52, 178)
    for row, words in enumerate(("Claude question", "Red Phone")):
        for col, char in enumerate(words.ljust(16)):
            lines = [int(x, 16) for x in GLYPHS[char].split()] + [0]
            for y, bits in enumerate(lines):
                for x in range(5):
                    top, left = 32 + row * cell[1] + y * (dot + gap), 38 + col * cell[0] + x * (dot + gap)
                    image[top:top + dot, left:left + dot] = (225, 240, 255) if bits >> (4 - x) & 1 else (12, 46, 164)
    file = FILM / "station-text.png"
    Image.fromarray(image).save(file)
    glass = bpy.context.scene.objects["LCD_glass"]
    corners = np.array([glass.matrix_world @ Vector(v) for v in glass.bound_box])
    low, high = corners.min(axis=0), corners.max(axis=0)
    front = low[1] - 0.00012
    mesh = bpy.data.meshes.new("Station text")
    mesh.from_pydata([(low[0], front, low[2]), (high[0], front, low[2]), (high[0], front, high[2]),
                      (low[0], front, high[2])], [], [(0, 1, 2, 3)])
    for loop, value in zip(mesh.uv_layers.new().data, ((0, 0), (1, 0), (1, 1), (0, 1))):
        loop.uv = value
    mat = glass.active_material.copy()
    mat.name = "Station text"
    node = mat.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = bpy.data.images.load(str(file))
    shader = mat.node_tree.nodes["Principled BSDF"]
    mat.node_tree.links.new(node.outputs["Color"], shader.inputs["Emission Color"])
    mesh.materials.append(mat)
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("Station text", mesh))


def rig_cord(scene):
    """Three shape keys pull the free end of the cord along X, Y and Z by 100 mm."""
    cord = scene.objects["Handset cord"]
    points = cord.data.splines[0].points
    base = np.empty((len(points), 4), np.float32)
    points.foreach_get("co", base.ravel())
    weight = 1 - np.clip(np.linspace(0, 1, len(points)) / 0.31, 0, 1) ** 2 * (
        3 - 2 * np.clip(np.linspace(0, 1, len(points)) / 0.31, 0, 1))
    cord["anchor"] = base[0, :3].tolist()
    cord.shape_key_add(name="Basis")
    for axis, name in enumerate("xyz"):
        block = cord.shape_key_add(name=f"Pull {name}", from_mix=False)
        block.slider_min, block.slider_max = -10, 10
        moved = base[:, :3].copy()
        moved[:, axis] += 0.1 * weight
        block.data.foreach_set("co", moved.ravel())


def build_set():
    FILM.mkdir(parents=True, exist_ok=True)
    scene, usb = assemble()
    bpy.context.view_layer.update()
    old = scene.objects["Connected line"]
    line, lead = path_samples(old.data), path_samples(usb)
    for obj in (old, scene.objects["USB cable"], scene.objects["Line cord"]):
        bpy.data.objects.remove(obj)
    inner = np.array([(0.17, 0.117, 0.026), (0.17, 0.088, 0.026), (0.2912, 0.088, 0.008)])
    route = np.vstack([line, inner, lead, (0.55, 0.142, 0.0080)])
    far = np.r_[0, np.cumsum(np.linalg.norm(np.diff(route, axis=0), axis=1))]
    mat = signal_material()
    tube("Phone lead", line, 0.0023, 0, mat)
    tube("USB lead", lead, 0.0021, far[len(line) + len(inner)], mat)
    mesh = bpy.data.meshes.new("Route")
    mesh.from_pydata(route.tolist(), [], [])
    mesh.use_fake_user = True
    lamp = bpy.data.lights.new("Signal glow", "POINT")
    lamp.color, lamp.shadow_soft_size, lamp.energy = (1, 0.03, 0.01), 0.008, 0
    scene.collection.objects.link(bpy.data.objects.new("Signal glow", lamp))
    scene.objects["Handset"]["rest"] = scene.objects["Handset"].location[:]
    scene.objects["Key 2"]["rest"] = scene.objects["Key 2"].location.z
    rig_cord(scene)
    station_text()
    bpy.ops.wm.save_as_mainfile(filepath=str(FILM / "set.blend"), compress=False)


def show_screen(scene, frame):
    """Put the picture from screen.mjs on the MacBook."""
    file = FILM / "screen" / f"{frame:04}.jpg"
    if not file.exists():
        return
    tree = scene.objects["Screen"].active_material.node_tree
    node = tree.nodes["macbook-screen"]
    old, node.image = node.image, bpy.data.images.load(str(file))
    bpy.data.images.remove(old)
    tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.55 - 0.15 * mood_at(frame / FPS)


def photos(scene):
    """The page shows the same phone on the same paper, once per theme."""
    film = Film(scene)
    film.prepare("01-keys")
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action)
    place, target = Vector((-0.42, -1.02, 0.36)), Vector((-0.115, 0.02, 0.066))
    scene.camera.location = place
    scene.camera.rotation_euler = (target - place).to_track_quat("-Z", "Y").to_euler()
    scene.camera.data.lens = 74
    scene.camera.data.dof.focus_distance = (Vector((0, 0, 0.07)) - place).length
    scene.camera.data.dof.aperture_fstop = 11
    scene.render.resolution_x, scene.render.resolution_y = 2400, 1350
    scene.cycles.samples = 48
    scene.render.use_motion_blur = False
    scene.render.image_settings.file_format = "JPEG"
    scene.render.image_settings.quality = 95
    for obj in scene.objects:
        if obj.type == "MESH" and obj.location.x > 0.15 and obj.parent is None and obj.name != "Backdrop":
            obj.hide_render = True
    for name in ("Hood", "Fascia", "Base", "Button_cap", "LCD_glass", "LCD_bezel", "Station text", "Phone lead"):
        scene.objects[name].hide_render = True
    for obj in scene.objects["VT-4 plug"].children_recursive:
        obj.hide_render = True
    for mood, t in (("light", 0), ("dark", 1)):
        set_mood(scene, "light", "dark", t)
        scene.render.filepath = str(FILM / f"photo-{mood}.jpg")
        bpy.ops.render.render(write_still=True)


def main(args):
    if "--set" in args:
        build_set()
        return
    draft, still = "--draft" in args, "--still" in args
    names = [a for a in args if not a.startswith("--")]
    bpy.ops.wm.open_mainfile(filepath=str(FILM / "set.blend"))
    scene = bpy.context.scene
    use_metal(scene)
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.render.resolution_percentage = 25 if draft else 50 if still else 100
    scene.cycles.samples = 10 if draft else 20
    scene.cycles.adaptive_threshold, scene.cycles.adaptive_min_samples = 0.05, 8
    scene.render.use_motion_blur = True
    scene.render.motion_blur_shutter = 0.5
    scene.render.image_settings.file_format = "JPEG" if draft or still else "PNG"
    if "--photos" in args:
        photos(scene)
        return
    film = Film(scene)
    if still:
        for moment in map(float, names):
            film.prepare(shot_at(moment))
            scene.frame_set(round(moment * FPS))
            show_screen(scene, round(moment * FPS))
            scene.render.filepath = str(FILM / "still" / f"{moment:05.2f}.jpg")
            bpy.ops.render.render(write_still=True)
        return
    folder = FILM / ("draft" if draft else "frames")
    for name in SHOTS:
        if names and not any(name.startswith(n) for n in names):
            continue
        frames = film.prepare(name)
        for frame in frames[::2] if draft else frames:
            path = folder / f"{frame:04}.{'jpg' if draft else 'png'}"
            if path.exists() and not draft:
                continue
            scene.frame_set(frame)
            show_screen(scene, frame)
            scene.cycles.seed = frame
            scene.render.filepath = str(path)
            bpy.ops.render.render(write_still=True)
            print("FRAME", name, frame, flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
