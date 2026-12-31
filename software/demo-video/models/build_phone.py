# /// script
# requires-python = "==3.13.*"
# dependencies = ["bpy==5.3.1", "numpy", "scipy", "scikit-image", "shapely", "pillow"]
# ///
"""Build the VEF TAp-01LX model. Write build/models/vef-phone.blend and vef-phone.glb."""

import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

import phone_shapes as S

OUT = Path(__file__).parent.parent / "build" / "models"
FONT = "/System/Library/Fonts/Supplemental/Futura.ttc"
MM = 0.001


def linear(r, g, b):
    return tuple(((c / 255 + 0.055) / 1.055) ** 2.4 if c > 10 else c / 255 / 12.92 for c in (r, g, b)) + (1.0,)


def build(parts):
    import bpy
    import bmesh  # Available after bpy loads.
    from mathutils import Matrix, Vector
    from PIL import Image, ImageDraw, ImageFont
    from shapely import LineString, Point, unary_union

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    def material(name, color, rough, **inputs):
        m = bpy.data.materials.new(name)
        if not m.node_tree:
            m.use_nodes = True
        node = m.node_tree.nodes["Principled BSDF"]
        node.inputs["Base Color"].default_value = color
        node.inputs["Roughness"].default_value = rough
        for key, value in inputs.items():
            node.inputs[key.replace("_", " ")].default_value = value
        return m

    def wear(m, low, high, bump, scale):
        """Vary the gloss and add a faint molded texture. The GLB keeps the plain values."""
        tree = m.node_tree
        node = tree.nodes["Principled BSDF"]
        coord = tree.nodes.new("ShaderNodeTexCoord")
        smudge = tree.nodes.new("ShaderNodeTexNoise")
        smudge.inputs["Scale"].default_value = 38
        smudge.inputs["Detail"].default_value = 6
        ramp = tree.nodes.new("ShaderNodeMapRange")
        ramp.inputs["From Min"].default_value, ramp.inputs["From Max"].default_value = 0.35, 0.7
        ramp.inputs["To Min"].default_value, ramp.inputs["To Max"].default_value = low, high
        grain = tree.nodes.new("ShaderNodeTexNoise")
        grain.inputs["Scale"].default_value = scale
        dent = tree.nodes.new("ShaderNodeBump")
        dent.inputs["Strength"].default_value = bump
        dent.inputs["Distance"].default_value = 0.00005
        link = tree.links.new
        link(coord.outputs["Object"], smudge.inputs["Vector"])
        link(coord.outputs["Object"], grain.inputs["Vector"])
        link(smudge.outputs[0], ramp.inputs["Value"])
        link(ramp.outputs["Result"], node.inputs["Roughness"])
        link(grain.outputs[0], dent.inputs["Height"])
        link(dent.outputs["Normal"], node.inputs["Normal"])

    red = material("Red plastic", linear(140, 19, 20), 0.2, IOR=1.5)
    wear(red, 0.17, 0.225, 0.04, 900)
    keys = material("Keypad plastic", linear(40, 38, 34), 0.42)
    wear(keys, 0.36, 0.5, 0.25, 2600)
    hooks = material("Hook plastic", linear(58, 54, 47), 0.3)
    cable = material("Cable", linear(24, 24, 25), 0.38)
    dark = material("Interior", linear(14, 13, 13), 0.8)
    ink = material("Legend", linear(238, 232, 208), 0.45)
    rubber = material("Feet", linear(104, 101, 82), 0.65)
    green = material("Plug insert", linear(132, 145, 72), 0.4)
    metal = material("Contacts", linear(196, 190, 176), 0.28, Metallic=1.0)
    clear = material("Clear window", (1, 1, 1, 1), 0.04, IOR=1.49, Transmission_Weight=1.0)
    frost = material("Window clips", linear(214, 190, 186), 0.35, Transmission_Weight=0.6)

    def place(name, data, mat, parent, at=(0, 0, 0)):
        obj = bpy.data.objects.new(name, data)
        scene.collection.objects.link(obj)
        obj.parent = parent
        obj.location = Vector(at) * MM
        if mat:
            data.materials.clear()
            data.materials.append(mat)
        return obj

    def surface(name):
        v, f, n = parts[name]
        mesh = bpy.data.meshes.new(name)
        mesh.vertices.add(len(v))
        mesh.vertices.foreach_set("co", (v * MM).ravel())
        mesh.loops.add(f.size)
        mesh.loops.foreach_set("vertex_index", f.ravel())
        mesh.polygons.add(len(f))
        mesh.polygons.foreach_set("loop_start", np.arange(0, f.size, 3, dtype=np.int32))
        mesh.update(calc_edges=True)
        mesh.shade_smooth()
        mesh.normals_split_custom_set_from_vertices(n)
        return mesh

    def solid(name, mat, parent, at, size=None, radius=None, height=None, bevel=0.4, sides=64):
        bm = bmesh.new()
        if size:
            bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Diagonal((*size, 1)))
        else:
            bmesh.ops.create_cone(bm, cap_ends=True, segments=sides, radius1=radius, radius2=radius, depth=height)
        if bevel:
            edges = [e for e in bm.edges if len(e.link_faces) == 2 and e.calc_face_angle() > 0.6]
            bmesh.ops.bevel(bm, geom=edges, offset=bevel, segments=3, profile=0.5, affect="EDGES")
        bm.transform(Matrix.Scale(MM, 4))
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        bm.free()
        mesh.shade_auto_smooth(angle=0.6) if hasattr(mesh, "shade_auto_smooth") else mesh.shade_smooth()
        if not hasattr(mesh, "shade_auto_smooth"):
            mesh.set_sharp_from_angle(angle=0.6)
        return place(name, mesh, mat, parent, at)

    def empty(name, parent=None, at=(0, 0, 0)):
        return place(name, None, None, parent, at)

    phone = empty("VEF phone")
    place("Case upper", surface("upper"), red, phone)
    place("Case lower", surface("lower"), red, phone)
    place("Cord tray", surface("tray"), red, phone)
    place("Case interior", surface("core"), dark, phone)

    # Keypad
    pad = empty("Keypad", phone, (0, S.KEYPAD_Y, float(S.deck_z(np.float64(S.KEYPAD_Y)))))
    pad.rotation_euler.x = math.atan(S.SLOPE)
    place("Keypad frame", surface("bezel"), keys, pad)
    cap = surface("key")

    def flat(shape):
        """Convert a shapely area into a filled curve."""
        curve = bpy.data.curves.new("legend", "CURVE")
        curve.dimensions, curve.fill_mode = "2D", "BOTH"
        for area in getattr(shape, "geoms", [shape]):
            for ring in (area.exterior, *area.interiors):
                pts = np.array(ring.coords)[:-1]
                line = curve.splines.new("POLY")
                line.points.add(len(pts) - 1)
                line.points.foreach_set("co", np.c_[pts, np.zeros(len(pts)), np.ones(len(pts))].ravel())
                line.use_cyclic_u = True
        return curve

    def text(char, height, weight):
        curve = bpy.data.curves.new("legend", "FONT")
        curve.font = font
        curve.body, curve.size, curve.offset = char, height / 0.74, weight
        curve.align_x, curve.align_y = "CENTER", "CENTER"
        curve.resolution_u = 8
        return curve

    font = bpy.data.fonts.load(FONT)
    line = lambda w, *pts: LineString(pts).buffer(w / 2)
    ray = lambda a: line(0.95, (0, 0), (2.9 * math.cos(a), 2.9 * math.sin(a)))
    symbols = {
        "star": unary_union([ray(k * math.pi / 3) for k in range(6)]),
        "hash": unary_union([line(0.65, (s * 2.15, -2.95), (s * 2.15, 2.95)) for s in (-1, 1)]
                         + [line(0.65, (-2.95, s * 2.2), (2.95, s * 2.2)) for s in (-1, 1)]),
        "mute": unary_union([Point(0, 0).buffer(2.65, 32) - Point(0, 0).buffer(2.25, 32),
                             line(0.4, (-3.4, -2.5), (3.4, 2.5)), line(0.4, (-3.4, 2.5), (3.4, -2.5)),
                             line(0.4, (2.45, -3.1), (2.45, 3.1))]),
        "store": unary_union([line(0.42, (-1.5, 2.0), (0, 3.4), (3.4, 0), (0, -3.4), (-1.6, -1.9)),
                              line(0.42, (-3.3, 0), (1.0, 0)), line(0.42, (0, 1.1), (1.1, 0), (0, -1.1))]),
        "redial": unary_union([Point(-1.35, 0).buffer(1.85, 32) - Point(-1.35, 0).buffer(1.4, 32),
                               Point(1.2, 0).buffer(2.0, 32)]),
    }
    rows = (("1", "2", "3", "mute"), ("4", "5", "6", "store"), ("7", "8", "9", "redial"), ("star", "0", "hash", "R"))
    for r, row in enumerate(rows):
        for c, name in enumerate(row):
            at = ((c - 1.5) * S.KEY_PITCH[0], (1.5 - r) * S.KEY_PITCH[1], 1.8)
            button = place(f"Key {name}", cap, keys, pad, at)
            curve = flat(symbols[name]) if name in symbols else text(name, 5.6 if name == "R" else 6.5,
                                                                     -0.01 if name == "R" else 0.13)
            holder = place("tmp", curve, None, None)
            bpy.context.view_layer.update()
            mesh = bpy.data.meshes.new_from_object(holder.evaluated_get(bpy.context.evaluated_depsgraph_get()))
            bpy.data.objects.remove(holder)
            bm = bmesh.new()
            bm.from_mesh(mesh)
            xs, ys = [v.co.x for v in bm.verts], [v.co.y for v in bm.verts]
            shift = Vector(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, 0))
            bmesh.ops.translate(bm, verts=bm.verts, vec=-shift)
            # Fold the flat legend along the creases of the key.
            for side in (-1, 1):
                bmesh.ops.bisect_plane(bm, geom=[*bm.verts, *bm.edges, *bm.faces], plane_co=(0, 0, 0),
                                       plane_no=(6.3, side * 7.4, 0))
            for v in bm.verts:
                v.co.z = float(S.key_top(v.co.x, v.co.y)) + 0.015
            for f in bm.faces:
                if f.normal.z < 0:
                    f.normal_flip()
            bm.transform(Matrix.Scale(MM, 4))
            bm.to_mesh(mesh)
            bm.free()
            place(f"Legend {name}", mesh, ink, button)
    solid("Key 5 mark", keys, bpy.data.objects["Key 5"], (0, -1.5, 4.15), radius=0.55, height=0.7, bevel=0.25)

    # Hooks, name window, volume wheel and feet
    blade = surface("hook")
    for side, x in (("left", -S.HOOK_X), ("right", S.HOOK_X)):
        place(f"Hook {side}", blade, hooks, phone, (x, 80, 58.0))
    window = empty("Name window", phone, (0, 101, float(S.window_z(101.0))))
    window.rotation_euler.x = math.atan(S.WINDOW_SLOPE)
    solid("Window cover", clear, window, (0, 0, -0.65), size=(52.6, 15.4, 1.1), bevel=0.2)
    for x in (-24.6, 24.6):
        solid("Window clip", frost, window, (x, 0.6, -1.7), size=(2.6, 12.6, 0.8), bevel=0.2)
    solid("Volume wheel", hooks, phone, (90, 38, 16.5), radius=9.4, height=15, bevel=0.8)
    solid("Volume pointer", hooks, phone, (90, 38, 8.8), size=(1.6, 15, 2.4), bevel=0.5)
    pad_mesh = surface("foot")
    for x in (-75, 75):
        for y in (-11, 90):
            place("Foot", pad_mesh, rubber, phone, (x, y, 0))

    # Rating label
    image = Image.new("RGB", (1160, 400), (236, 228, 196))
    draw = ImageDraw.Draw(image)
    face = lambda size, index=0: ImageFont.truetype(FONT, size, index=index)
    arial = lambda size: ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", size)
    for top, words, size in ((32, "VEF-Tranzistors", 66), (202, "TAp-01LX", 96)):
        draw.rounded_rectangle((36, top, 566, top + (130 if top < 99 else 146)), 18, outline=(25, 22, 20), width=6)
        draw.text((301, top + (64 if top < 99 else 74)), words, (25, 22, 20), face(size), anchor="mm", stroke_width=2)
    for xy, words, size in (((622, 58), "N", 44), ((622, 138), "TKN", 46), ((624, 342), "AE12", 32),
                            ((792, 342), "PP9-\u042d03781-04", 34)):
        draw.text(xy, words, (25, 22, 20), arial(size), anchor="lm")
    draw.ellipse((588, 178, 700, 296), fill=(25, 22, 20))
    draw.text((640, 238), "PG", (236, 228, 196), face(60), anchor="mm")
    draw.text((716, 238), "T", (25, 22, 20), arial(60), anchor="mm")
    OUT.mkdir(parents=True, exist_ok=True)
    image.save(OUT / "label.png")
    paper = material("Label", (1, 1, 1, 1), 0.55)
    node = paper.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = bpy.data.images.load(str(OUT / "label.png"))
    node.image.pack()
    paper.node_tree.links.new(node.outputs["Color"], paper.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    mesh = bpy.data.meshes.new("Label")
    mesh.from_pydata([(x * MM, y * MM, (S.BASE_Z - 0.06) * MM) for x, y in ((46, 26), (-46, 26), (-46, 57), (46, 57))], [], [(3, 2, 1, 0)])
    uv = mesh.uv_layers.new()
    for loop, value in zip(uv.data, ((0, 1), (1, 1), (1, 0), (0, 0))):
        loop.uv = value
    place("Rating label", mesh, paper, phone)

    # Handset
    handset = empty("Handset", phone, (0, S.CRADLE_Y, S.HANDSET_Z))
    place("Handset case", surface("handset"), red, handset)
    for x in (-S.PLUG_X, S.PLUG_X):
        z = float(S.grip_z(x))
        solid("Screw cap", cable, handset, (x, 0, z + 0.9), radius=3.55, height=2.2, bevel=0.35)
        solid("Screw cap slot", dark, handset, (x, 0, z - 0.2), size=(2.0, 0.7, 0.14), bevel=0)
    solid("Microphone", dark, handset, (S.MIC_X, 0, -6), radius=21, height=5, bevel=0).rotation_euler.y = -0.26
    solid("Earpiece", dark, handset, (S.EAR_X, 0, -2), radius=8, height=4, bevel=0).rotation_euler.y = 0.26

    # Cords
    def tube(name, points, radius, parent, mat=cable, sides=4):
        curve = bpy.data.curves.new(name, "CURVE")
        curve.dimensions, curve.bevel_depth, curve.bevel_resolution = "3D", radius * MM, sides
        curve.use_fill_caps = True
        path = curve.splines.new("POLY")
        path.points.add(len(points) - 1)
        path.points.foreach_set("co", np.c_[np.array(points) * MM, np.ones(len(points))].ravel())
        path.use_smooth = True
        return place(name, curve, mat, parent)

    def smooth(points, count):
        from scipy.interpolate import PchipInterpolator, CubicSpline
        p = np.array(points, float)
        t = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1) ** 0.5)]
        fine = CubicSpline(t, p)(np.linspace(0, t[-1], 4000))
        length = np.r_[0, np.cumsum(np.linalg.norm(np.diff(fine, axis=0), axis=1))]
        return np.stack([np.interp(np.linspace(0, length[-1], count), length, fine[:, i]) for i in range(3)], 1), length[-1]

    def coil(points, radius=6.6, pitch=4.7, lead=17):
        _, length = smooth(points, 10)
        turns = (length - 2 * lead) / pitch
        path, _ = smooth(points, int(turns * 26))
        tangent = np.gradient(path, axis=0)
        tangent /= np.linalg.norm(tangent, axis=1)[:, None]
        normal = np.cross(tangent[0], (0, 1, 0.2))
        frames = []
        for t in tangent:
            normal = normal - t * (normal @ t)
            normal /= np.linalg.norm(normal)
            frames.append(normal)
        frames = np.array(frames)
        other = np.cross(tangent, frames)
        s = np.linspace(0, length, len(path))
        size = radius * S.step(np.minimum(s, length - s), lead * 0.55, lead * 1.5)[:, None]
        a = (2 * np.pi * s / pitch)[:, None]
        return path + size * (frames * np.cos(a) + other * np.sin(a))

    tube("Handset cord", coil([(-115, 80, 71.5), (-123, 80, 69), (-134, 78, 52), (-142, 69, 26), (-148, 48, 9.5),
                               (-153, 5, 8.5), (-154, -60, 8.5), (-138, -103, 8.5), (-119, -70, 8.5), (-117, 0, 8.5),
                               (-117, 60, 8.5), (-118, 112, 8.5), (-111, 141, 8.5), (-96, 150, 11), (-89.3, 138, 13),
                               (-89.3, 117, 13)]), 1.9, phone, sides=3)
    line_path, _ = smooth([(-69.5, 117, 13), (-69.5, 140, 11), (-66, 166, 4), (-40, 205, 2.4), (20, 225, 2.4),
                           (90, 215, 2.4), (150, 180, 4), (170, 152, 8.6), (178, 134, 9.4), (180, 118, 9.4)], 160)
    tube("Line cord", line_path, 2.3, phone)
    for x, r in ((-69.5, 3.6), (-89.3, 3.2)):
        sleeve = empty("Cord sleeve", phone, (x, 115, 13))
        for i in range(11):
            k = r * (1 - 0.018 * i)
            ring = solid("Sleeve ring", cable, sleeve, (0, i * 1.9, -0.02 * i * i if x > -80 else 0), radius=k, height=1.45, bevel=0.35, sides=32)
            ring.rotation_euler.x = math.pi / 2
            neck = solid("Sleeve neck", cable, sleeve, (0, i * 1.9 + 0.95, 0), radius=k * 0.84, height=1.2, bevel=0, sides=32)
            neck.rotation_euler.x = math.pi / 2

    # VT-4 plug with the pins up
    plug = empty("VT-4 plug", None, (180, 82, 0))
    solid("Plug case", cable, plug, (0, 0, 7), size=(36, 36, 14), bevel=0.7)
    solid("Plug insert", green, plug, (0, 0, 13.8), size=(32.6, 32.6, 1), bevel=0.2)
    solid("Plug key", green, plug, (0, 12.5, 17), size=(3.4, 6, 7), bevel=0.8)
    for x in (-5.5, 5.5):
        for y in (-12.5, 4.5):
            solid("Plug pin", metal, plug, (x, y, 21), size=(0.9, 6, 14.5), bevel=0.25)
    for x in (-11.9, 11.9):
        for y in (-12.3, 4.2):
            solid("Plug nut seat", dark, plug, (x, y, 14.1), radius=3.4, height=0.5, bevel=0, sides=6)
            solid("Plug nut", metal, plug, (x, y, 14.1), radius=2.9, height=1.2, bevel=0.25, sides=6)
            solid("Plug screw", metal, plug, (x, y, 14.4), radius=1.3, height=1.2, bevel=0.2)
        solid("Plug hole", dark, plug, (x, -4, 14.1), radius=1.2, height=0.5, bevel=0)
    solid("Plug sleeve", cable, plug, (0, 27, 8.8), radius=4, height=21, bevel=1.2).rotation_euler.x = math.pi / 2

    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "vef-phone.blend"), compress=True)
    if "--no-glb" in sys.argv:
        return
    # The web model gets fewer triangles.
    budget = {"upper": 130_000, "lower": 130_000, "core": 6_000, "handset": 110_000, "bezel": 50_000, "key": 5_000,
              "hook": 5_000, "foot": 5_000}
    for name, count in budget.items():
        mesh = bpy.data.meshes[name]
        holder = place("tmp", mesh, None, None)
        thin = holder.modifiers.new("Decimate", "DECIMATE")
        thin.ratio = count / len(mesh.polygons)
        light = bpy.data.meshes.new_from_object(holder.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        bpy.data.objects.remove(holder)
        light.shade_smooth()
        points = np.empty(len(light.vertices) * 3)
        light.vertices.foreach_get("co", points)
        light.normals_split_custom_set_from_vertices(S.normals(name, points.reshape(-1, 3) / MM))
        mesh.user_remap(light)
    bpy.ops.export_scene.gltf(filepath=str(OUT / "vef-phone.glb"), export_format="GLB", export_apply=True)


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as pool:
        meshes = dict(zip(S.PARTS, pool.map(S.polygonize, S.PARTS)))
    build(meshes)
