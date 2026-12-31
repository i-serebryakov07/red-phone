"""Stage the printed station next to the VEF phone in Blender."""

import math

import bpy
from mathutils import Vector


def add_station(directory):
    # Linear RGB estimates from the printed enclosure under neutral light.
    cyan = (0.003, 0.235, 0.39)
    colors = {
        "Hood": (0.87, 0.65, 0.32),
        "Fascia": cyan,
        "Base": cyan,
        "Button_cap": (0.68, 0.006, 0.012),
        "LCD_glass": (0.003, 0.009, 0.028),
        "LCD_bezel": (0.005, 0.006, 0.009),
    }
    origin = Vector((0.231, 0.049, 0))
    for name, color in colors.items():
        bpy.ops.wm.stl_import(filepath=str(directory / f"{name}.stl"), global_scale=0.001)
        part = bpy.context.object
        part.location = origin
        bevel = part.modifiers.new("Printed edges", "BEVEL")
        bevel.width, bevel.segments = 0.00032, 3
        bevel.harden_normals = True
        material = bpy.data.materials.new(name)
        if not material.node_tree:
            material.use_nodes = True
        nodes = material.node_tree.nodes
        shader = nodes["Principled BSDF"]
        shader.inputs["Base Color"].default_value = (*color, 1)
        shader.inputs["Roughness"].default_value = 0.15 if name == "LCD_glass" else 0.39
        if not name.startswith("LCD"):
            grain = nodes.new("ShaderNodeTexNoise")
            grain.inputs["Scale"].default_value = 450
            bump = nodes.new("ShaderNodeBump")
            bump.inputs["Strength"].default_value = 0.19
            bump.inputs["Distance"].default_value = 0.00008
            links = material.node_tree.links
            links.new(grain.outputs["Fac"], bump.inputs["Height"])
            links.new(bump.outputs["Normal"], shader.inputs["Normal"])
        part.data.materials.append(material)

    # Seat the plug at the rear socket and route its lead behind the phone.
    plug = bpy.data.objects["VT-4 plug"]
    plug.location = origin + Vector((-0.0615, 0.077, 0.026))
    plug.rotation_euler = (math.pi / 2, math.pi / 2, 0)
    original = bpy.data.objects["Line cord"]
    original.hide_render = True
    lead = bpy.data.curves.new("Connected line", "CURVE")
    lead.dimensions = "3D"
    lead.bevel_depth = 0.0023
    lead.bevel_resolution = 5
    lead.materials.append(original.active_material)
    points = [
        (-69.5, 117, 13), (-69.5, 145, 10), (-50, 192, 2.4),
        (85, 219, 2.4), (222, 187, 3), (229, 134, 20),
        (207, 117.2, 26), (196, 117.2, 26),
    ]
    path = lead.splines.new("BEZIER")
    path.bezier_points.add(len(points) - 1)
    for point, position in zip(path.bezier_points, points):
        point.co = Vector(position) / 1000
        point.handle_left_type = point.handle_right_type = "AUTO"
    bpy.context.scene.collection.objects.link(bpy.data.objects.new(lead.name, lead))
