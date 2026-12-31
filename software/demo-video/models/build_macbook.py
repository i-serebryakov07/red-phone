# /// script
# requires-python = "==3.13.*"
# dependencies = ["bpy==5.3.1", "numpy", "pillow"]
# ///
"""Build the silver 14-inch MacBook Pro and render a studio view."""

from math import cos, pi, radians, sin
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from PIL import Image, ImageDraw, ImageFont

from render_phone import MODELS, light, use_metal

FONTS = Path("/System/Library/Fonts")
MM = 0.001
MODEL = "MacBook Pro 14"


def material(name, color, metallic=0, roughness=0.36):
    mat = bpy.data.materials.new(name)
    if not mat.node_tree:
        mat.use_nodes = True
    mat.diffuse_color = (*color, 1)
    shader = mat.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = mat.diffuse_color
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["Roughness"].default_value = roughness
    return mat


def texture(mat, image, name):
    file = MODELS / f"{name}.png"
    image.save(file)
    tree = mat.node_tree
    node = tree.nodes.new("ShaderNodeTexImage")
    tree.nodes.active = node
    node.name = node.label = name
    node.location = (-560, 270)
    node.image = bpy.data.images.load(str(file))
    node.image.pack()
    return node


def place(name, data, parent, position):
    obj = bpy.data.objects.new(name, data)
    bpy.data.collections[MODEL].objects.link(obj)
    obj.parent = parent
    obj.location = Vector(position) * MM
    if data is None:
        obj.empty_display_size = 0.018
    return obj


def mesh_object(name, parent, position, mat, vertices, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(np.array(vertices) * MM, [], faces)
    mesh.materials.append(mat)
    mesh.update()
    return place(name, mesh, parent, position)


def outline(width, depth, radius, steps=10):
    for i, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        x, y = sx * (width / 2 - radius), sy * (depth / 2 - radius)
        for k in range(steps + 1):
            angle = (i + k / steps) * pi / 2
            yield x + radius * cos(angle), y + radius * sin(angle)


def shell(name, parent, mat, position, size, radius, bottom=0, top=0):
    """Sweep a rounded rectangle. The two edge radii can differ from the corner radius."""
    width, depth, height = size
    vertices, faces = [], []
    for sign, bevel in ((-1, bottom), (1, top)):
        steps = range(6) if bevel else range(1)
        for i in steps if sign < 0 else reversed(steps):
            angle = i * pi / 10
            inset = bevel * (1 - sin(angle))
            z = sign * (height / 2 - bevel * (1 - cos(angle)))
            start = len(vertices)
            vertices.extend((x, y, z) for x, y in outline(width - 2 * inset, depth - 2 * inset, radius - inset))
            n = len(vertices) - start
            if start:
                for k in range(n):
                    a, b = start + k, start + (k + 1) % n
                    faces.append((a - n, b - n, b, a))
    sides = len(faces)
    faces.extend([list(reversed(range(n))), list(range(start, start + n))])
    obj = mesh_object(name, parent, position, mat, vertices, faces)
    for face in obj.data.polygons[:sides]:
        face.use_smooth = True
    return obj


def cut(body, tool, operation="DIFFERENCE"):
    bpy.context.view_layer.objects.active = body
    mod = body.modifiers.new("Pocket", "BOOLEAN")
    mod.operation, mod.object = operation, tool
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(tool, do_unlink=True)


def map_uv(obj, width, height, x=0, y=0):
    mesh = obj.data
    layer = mesh.uv_layers.new()
    for loop in mesh.loops:
        p = mesh.vertices[loop.vertex_index].co / MM
        layer.data[loop.index].uv = ((p.x + x) / width + 0.5, (p.y + y) / height + 0.5)


def deck(root, silver, black, rubber):
    # The lower edge rolls under the case. The upper edge meets the glass seal.
    case = shell("Unibody", root, silver, (0, 0, 6.57), (312.6, 221.2, 9.7), 10.4, 5.2, 0.32)
    shell("Bottom plate", root, silver, (0, 0, 1.64), (301.8, 210.4, 0.3), 5, 0.12)
    for x in (-136, 136):
        for y in (-86, 86):
            shell("Foot", root, rubber, (x, y, 0.8), (18.7, 18.7, 1.6), 9.34, 1.1)
    cut(case, shell("Lip", root, silver, (0, -111.2, 12.6), (55, 8, 9), 3.9, 3.8))
    cut(case, shell("Well", root, silver, (0, 36.5, 11.6), (279.6, 115.3, 3.6), 5, 0.6))
    shell("Keyboard well", root, black, (0, 36.5, 10.04), (279.35, 115.05, 0.48), 4.9, 0.2, 0.18)
    cut(case, shell("Pocket", root, silver, (0, -64.6, 11.5), (130, 81.4, 1.6), 5))
    shell("Trackpad seal", root, black, (0, -64.6, 10.88), (129.94, 81.34, 0.32), 4.97)
    pad = material("Etched glass", (0.50, 0.52, 0.54), 0.68, 0.36)
    shell("Trackpad", root, pad, (0, -64.6, 11.18), (129.55, 80.95, 0.44), 4.8, 0, 0.14)

    def port(name, side, y, width, height, radius, surface=black):
        # The local Z axis points out of the side wall.
        def insert(label, mat, offset, w, h, r, thickness):
            part = shell(label, root, mat, (side * (156.3 + offset), y, 8.05),
                         (h, w, thickness), r)
            part.rotation_euler.y = side * pi / 2
            return part

        cutter = insert("Port cut", silver, -0.75, width, height, radius, 4)
        socket = insert(name, surface, -1.32, width, height, radius, 0.4)
        if name == "HDMI":
            # Local +X points down. Extend the lower corner arcs with a diagonal segment.
            for part in (cutter, socket):
                for v in part.data.vertices:
                    if v.co.x > 0:
                        if v.co.x / MM < height / 2 - radius * 0.3:
                            v.co.x -= 1.35 * MM
                        else:
                            v.co.y -= 1.85 * MM * np.sign(v.co.y)
                part.data.update()
        cut(case, cutter)
        if name.startswith("USB"):
            insert("USB-C tongue", rubber, -0.66, 6.5, 0.68, 0.29, 0.95)
        elif name == "MagSafe 3":
            insert("Contact strip", black, -0.94, 10.3, 1.65, 0.8, 0.42)
            for i in range(-2, 3):
                pin = insert("Contact", silver, -0.71, 0.47, 0.47, 0.23, 0.12)
                pin.location.y += 0.00175 * i
        elif name == "HDMI":
            insert("HDMI tongue", rubber, -0.72, 10.3, 0.8, 0.23, 0.9)

    port("MagSafe 3", -1, 85.6, 16, 3.3, 1.6, pad)
    port("USB-C left rear", -1, 69, 9.2, 3.4, 1.69)
    port("USB-C left front", -1, 55.6, 9.2, 3.4, 1.69)
    port("Headphones", -1, 44, 3.65, 3.65, 1.82)
    port("HDMI", 1, 85.6, 13.6, 4.45, 0.55)
    port("USB-C right", 1, 69, 9.2, 3.4, 1.69)
    port("SDXC", 1, 46.9, 24.7, 2.55, 1.26)
    # Round the rear shoulders so the glass clears the case as the lid closes.
    profile = shell("Rear shoulder profile", root, silver, (0, -9.38, -3.56), (30, 240, 320), 3.32)
    profile.rotation_euler.y = pi / 2
    cut(case, profile, "INTERSECT")
    # The clutch sits in a cutout below the palm rest surface.
    cut(case, shell("Clutch channel", root, silver, (0, 109, 9.5), (238, 13, 10), 0.55, 0.32))
    shell("Vent recess", root, black, (0, 106.3, 5.47), (237.8, 7.5, 2), 0.5)
    for i in range(-12, 13):
        shell("Vent rib", root, rubber, (8 * i, 109.9, 5.68), (0.85, 0.65, 2.15), 0.25)

    def barrel(name, x, length, radius, mat):
        # The end faces are flat. Only the cylindrical surface catches the strip light.
        part = shell(name, root, mat, (x, 106.4, 8.1),
                     (2 * radius, 2 * radius, length), radius - 0.001, 0.09, 0.09)
        part.rotation_euler.y = pi / 2

    barrel("Clutch cover", 0, 206.6, 3.06, black)
    for side in (-1, 1):
        barrel("Clutch sleeve", side * 111.1, 15.15, 3.1, silver)
        barrel("Clutch joint", side * 111, 16, 2.92, rubber)
    edge = case.modifiers.new("Machined edges", "BEVEL")
    edge.width, edge.segments, edge.harden_normals = 0.00012, 3, True
    edge.use_clamp_overlap = False
    case.modifiers.new("Flat faces", "WEIGHTED_NORMAL")
    for side in (-1, 1):
        vertices, faces = [], []
        for j in range(122):
            for i in range(16):
                x = side * 147.45 + (i - 7.5) * 0.87
                y = 36.5 + (j - 60.5) * 0.87
                faces.append(range(len(vertices), len(vertices) + 10))
                vertices.extend((x + 0.17 * cos(a), y + 0.17 * sin(a), 11.43)
                                for a in np.arange(10) * pi / 5)
        mesh_object("Speaker grille", root, (0, 0, 0), black, vertices, faces)


def keyboard(root, black):
    # All keycaps share one texture. Each cap keeps its legends when it moves.
    keys = place("Magic Keyboard", None, root, (0, 36.5, 0))
    key = material("Keycaps", (0.008, 0.009, 0.012), 0.05, 0.41)
    scale = 16
    atlas = Image.new("RGB", (280 * scale, 116 * scale), (22, 24, 28))
    draw = ImageDraw.Draw(atlas)
    white = (241, 242, 245)
    rows = [
        [("esc", 1.5), *[f"F{i}" for i in range(1, 13)], "Touch ID"],
        [*"`1234567890-=", ("delete", 1.5)],
        [("tab", 1.5), *"QWERTYUIOP[]\\"],
        [("caps lock", 1.75), *"ASDFGHJKL;'", ("return", 1.75)],
        [("shift", 2.25), *"ZXCVBNM,./", ("shift", 2.25)],
        ["fn", "control", "option", ("command", 1.25), ("space", 5),
         ("command", 1.25), "option", "left", "down", "right"],
    ]
    shifted = dict(zip("`1234567890-=[]\\;',./", '~!@#$%^&*()_+{}|:"<>?'))
    symbols = {"control": "⌃", "option": "⌥", "command": "⌘"}
    for row, labels in enumerate(rows):
        cursor = -7.25
        for index, item in enumerate(labels):
            label, units = item if isinstance(item, tuple) else (item, 1)
            x, y = (cursor + units / 2) * 19, (2.5 - row) * 18.5
            w = units * 19 - 2
            cursor += units

            def cap(title, cy, h):
                obj = shell(f"Mac key {title}", keys, key, (x, cy, 10.91), (w, h, 1.26), 1.95, 0.13, 0.55)
                map_uv(obj, 280, 116, x, cy)
                return obj

            def legend(text, size, dx=0, dy=0, font="SFNS.ttf"):
                face = ImageFont.truetype(FONTS / font, round(size * scale))
                l, t, r, b = face.getbbox(text)
                center = ((140 + x + dx) * scale - (l + r) / 2, (58 - y - dy) * scale - (t + b) / 2)
                draw.text(center, text, white, face)

            if label in ("left", "down", "right"):
                cap(label, y - 4.25, 7.8)
                legend({"left": "◀", "down": "▼", "right": "▶"}[label], 2.6, 0, -4.25, "Apple Symbols.ttf")
                if label == "down":
                    cap("up", y + 4.25, 7.8)
                    legend("▲", 2.6, 0, 4.25, "Apple Symbols.ttf")
                continue
            obj = cap(label, y, 16.65)
            if label == "Touch ID":
                shell("Sensor rim", obj, black, (0, 0, 0.66), (10.4, 10.4, 0.13), 5.19)
                sensor = material("Touch ID glass", (0.017, 0.018, 0.022), 0.18, 0.26)
                shell("Sensor", obj, sensor, (0, 0, 0.71), (9.7, 9.7, 0.14), 4.84, 0, 0.06)
            elif row == 0 and index:
                legend(label, 2.5, 0, -4.45)
                function_icon(draw, (140 + x) * scale, (58 - y - 2) * scale, index, white)
            elif label in shifted:
                legend(shifted[label], 4.25, 0, 3.25)
                legend(label, 4.7, 0, -3.25)
            elif len(label) == 1:
                legend(label, 5.1)
            elif label in symbols:
                legend(symbols[label], 4.2, (w / 2 - 4.6) * (1 if x > 0 else -1), 3.7)
                legend(label, 3.15, 0, -4)
            elif label != "space":
                dx = (w / 2 - 3.3 - len(label) * 0.79) * (1 if x > 0 or label == "fn" else -1)
                legend(label, 3.3, dx, -4)
                if label == "caps lock":
                    legend("●", 1.5, -11.8, 4.6)
                if label == "fn":
                    legend("◎", 4.5, -3.8, -3.8, "Apple Symbols.ttf")
        assert cursor == 7.25
    assert len(keys.children) == 78
    node = texture(key, atlas, "macbook-keycaps")
    shader = key.node_tree.nodes["Principled BSDF"]
    for socket in ("Base Color", "Emission Color"):
        key.node_tree.links.new(node.outputs["Color"], shader.inputs[socket])
    shader.inputs["Emission Strength"].default_value = 0.32


def function_icon(draw, x, y, index, color):
    def line(*points):
        draw.line([(x + a, y + b) for a, b in points], color, 4, joint="curve")

    def box(a, b, c, d):
        return x + a, y + b, x + c, y + d

    if index <= 2:
        r = 11 if index == 1 else 15
        draw.ellipse(box(-r, -r, r, r), outline=color, width=4)
        for a in np.arange(8) * pi / 4:
            line(*[(d * cos(a), d * sin(a)) for d in (r + 6, r + 12)])
    elif index == 3:
        for rect in [(-32, -19, 3, -2), (-19, 6, 3, 19), (11, -19, 30, 19)]:
            draw.rounded_rectangle(box(*rect), 4, outline=color, width=4)
    elif index == 4:
        draw.ellipse(box(-23, -23, 12, 12), outline=color, width=4)
        line((7, 7), (24, 24))
    elif index == 5:
        draw.rounded_rectangle(box(-9, -26, 9, 6), 9, outline=color, width=4)
        draw.arc(box(-17, -16, 17, 16), 0, 180, color, 4)
        line((0, 15), (0, 25))
        line((-10, 25), (10, 25))
    elif index == 6:
        draw.arc(box(-23, -23, 23, 23), 12, 256, color, 4)
        draw.arc(box(-6, -34, 34, 6), 124, 222, color, 4)
        line((-5, -23), (-5, -12), (1, 0), (12, 5), (22, 5))
    elif index <= 9:
        sign = -1 if index == 7 else 1
        for a in (-31, 1):
            if index == 8 and a == 1:
                for i in (9, 23):
                    line((i, -19), (i, 19))
            else:
                line((sign * a, -18), (sign * (a + 29), 0), (sign * a, 18), (sign * a, -18))
    else:
        line((-23, -8), (-13, -8), (0, -19), (0, 19), (-13, 8), (-23, 8), (-23, -8))
        if index == 10:
            line((-20, -23), (20, 23))
        for r in range(14, 14 + (index - 10) * 10, 10):
            draw.arc(box(-r, -r, r, r), -53, 53, color, 4)


def desktop():
    """A still from the storyboard for screen and reflection tests."""
    x = np.linspace(-1, 1, 3024, dtype=np.float32)[None, :]
    y = np.linspace(-1, 1, 1964, dtype=np.float32)[:, None]
    rgb = np.zeros((1964, 3024, 3), dtype=np.float32)
    rgb[:] = (12, 10, 20)
    for i in range(7):
        d = y - 0.53 * np.sin(2.7 * x + i * 0.38) + 0.75 * x + 0.42 - i * 0.18
        glow = np.exp(-abs(d) * 5) * (d > 0)
        rgb *= (1 - 0.86 * (d < 0))[:, :, None]
        rgb += glow[:, :, None] * (244, 24 + i * 5, 37 + i * 4)
        rgb += np.exp(-abs(d) * 145)[:, :, None] * (80, 62, 55)
    image = Image.fromarray(np.clip(rgb, 0, 255).astype("uint8"))
    draw = ImageDraw.Draw(image)

    def text(at, value, size=63, color="#f0f1f3", font="Menlo.ttc"):
        draw.text(at, value, color, ImageFont.truetype(FONTS / font, size), anchor="lm")

    draw.rectangle((0, 0, 3024, 74), "#21141d")
    text((60, 36), "    Terminal     Shell     Edit     View     Window     Help", 36, font="SFNS.ttf")
    text((2790, 36), "9:41 AM", 36, font="SFNS.ttf")
    draw.rounded_rectangle((2678, 24, 2744, 51), 5, outline="white", width=3)
    draw.rectangle((2684, 30, 2733, 45), "white")
    draw.rounded_rectangle((280, 400, 2744, 1610), 40, "#121318", "#64636a", 3)
    draw.rounded_rectangle((283, 403, 2741, 510), 38, "#2c2d33")
    draw.rectangle((283, 464, 2741, 509), "#2c2d33")
    for x, color in zip((344, 406, 468), ("#ff605c", "#ffbd44", "#00ca4e")):
        draw.ellipse((x - 18, 438, x + 18, 474), color)
    text((1310, 457), "red-phone  —  codex", 43, "#d4d6db", "SFNS.ttf")
    text((396, 657), "~/red-phone", 52, "#92caff")
    text((396, 760), "$ codex", 61)
    text((396, 970), "OpenAI Codex", 67, "#eeeff4")
    text((396, 1160), "›", 82, "#ff625c")
    text((486, 1160), "Hey Codex, build me a landing page for Red Phone.", 66)
    draw.rectangle((2452, 1124, 2484, 1196), "#ff625c")
    return image


def display(root, silver, black, rubber):
    # Local +Y runs up the panel. Local +Z points toward the viewer.
    pivot = place("Display hinge", None, root, (0, 108.05, 8.1))
    pivot.rotation_euler.x = radians(75)
    lid = place("Display assembly", None, pivot, (0, 0.35, -3.75))
    shell("Aluminium lid", lid, silver, (0, 107.7, -2.04), (312.6, 221.2, 3.22), 10.4, 1.65, 0.23)
    shell("Display seal", lid, rubber, (0, 107.7, -0.36), (311.6, 220.2, 0.76), 10, 0, 0.32)
    glass = material("Black glass", (0.002, 0.002, 0.003), 0.1, 0.115)
    shell("Bezel", lid, glass, (0, 107.7, -0.16), (309.8, 218.4, 0.48), 9, 0, 0.2)
    panel = material("Retina display", (0.001, 0.001, 0.001), 0.04, 0.16)
    node = texture(panel, desktop(), "macbook-screen")
    shader = panel.node_tree.nodes["Principled BSDF"]
    panel.node_tree.links.new(node.outputs["Color"], shader.inputs["Emission Color"])
    shader.inputs["Emission Strength"].default_value = 1.5
    # The lower corners are square. The notch masks the center of the menu bar.
    edge = list(outline(302.4, 196.4, 6.4))[:22] + [(-151.2, -98.2), (151.2, -98.2)]
    screen = mesh_object("Screen", lid, (0, 115, 0.105), panel,
                         [(x, y, 0) for x, y in edge], [list(range(len(edge)))])
    map_uv(screen, 302.4, 196.4)
    shell("Camera notch", lid, glass, (0, 210.75, 0.124), (34.6, 9.9, 0.03), 2.4)
    shell("Camera ring", lid, black, (0, 209.6, 0.155), (2.9, 2.9, 0.04), 1.44)
    lens = material("Camera lens", (0.007, 0.012, 0.034), 0.5, 0.08)
    shell("FaceTime camera", lid, lens, (0, 209.6, 0.18), (1.95, 1.95, 0.04), 0.97)

    logo = Image.new("RGBA", (1024, 1024))
    font = ImageFont.truetype(FONTS / "SFNS.ttf", 1180)
    ImageDraw.Draw(logo).text((512, 512), "", "white", font, anchor="mm")
    mirror = material("Polished logo", (0.058, 0.059, 0.062), 0.97, 0.055)
    mask = texture(mirror, logo, "macbook-logo")
    mirror.node_tree.links.new(mask.outputs["Alpha"], mirror.node_tree.nodes["Principled BSDF"].inputs["Alpha"])
    badge = mesh_object("Apple", lid, (0, 107.7, -3.66), mirror,
                        [(-22, -22, 0), (22, -22, 0), (22, 22, 0), (-22, 22, 0)], [(0, 1, 2, 3)])
    badge.rotation_euler.y = pi
    map_uv(badge, 44, 44)


def studio(scene):
    bpy.ops.mesh.primitive_plane_add(size=6)
    bpy.context.object.name = "Studio floor"
    bpy.context.object.data.materials.append(material("Floor", (0.009, 0.009, 0.012), 0.14, 0.31))
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (0.055, 0.058, 0.065)
    light("Softbox", (-0.45, -0.28, 0.76), (0, 0, 0), (0.65, 0.48), 10, (1, 0.96, 0.92))
    light("Rim", (0.35, 0.49, 0.48), (0, 0, 0.1), (0.65, 0.12), 9, (0.8, 0.86, 1))
    light("Strip", (0.62, -0.1, 0.18), (0, 0, 0.05), (0.17, 0.52), 3)
    light("Red bounce", (-0.42, 0.24, 0.13), (-0.14, 0, 0), (0.2, 0.4), 1.6, (1, 0.012, 0.005))
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(camera)
    camera.location = (-0.345, -0.67, 0.34)
    camera.rotation_euler = (Vector((0, 0.045, 0.077)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera.data.lens, camera.data.clip_start = 45, 0.005
    scene.camera = camera
    use_metal(scene)
    scene.cycles.samples, scene.cycles.use_denoising = 48, True
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.view_settings.view_transform = "AgX"
    scene.render.filepath = "//macbook-pro-14.png"
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            area.spaces.active.region_3d.view_perspective = "CAMERA"
            area.spaces.active.shading.color_type = "TEXTURE"
            area.spaces.active.overlay.show_overlays = False


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    scene.collection.children.link(bpy.data.collections.new(MODEL))
    root = place(MODEL, None, None, (0, 0, 0))
    silver = material("Anodized silver", (0.57, 0.59, 0.62), 0.8, 0.3)
    black = material("Recesses", (0.002, 0.002, 0.003), 0, 0.6)
    rubber = material("Graphite", (0.021, 0.022, 0.026), 0.08, 0.43)
    deck(root, silver, black, rubber)
    keyboard(root, black)
    display(root, silver, black, rubber)
    studio(scene)
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = root
    root.select_set(True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(MODELS / "macbook-pro-14.blend"), compress=True)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    build()
