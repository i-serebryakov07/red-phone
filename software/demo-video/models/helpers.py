"""Shared helpers for the film set: materials, boxes and cables."""

import bpy
import numpy as np
from mathutils import Vector
from mathutils.geometry import interpolate_bezier


def material(name, color, metallic=0, roughness=0.36):
    mat = bpy.data.materials.new(name)
    if not mat.node_tree:
        mat.use_nodes = True
    shader = mat.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["Roughness"].default_value = roughness
    return mat


def box(name, center, size, radius, mat):
    bpy.ops.mesh.primitive_cube_add(size=1, location=Vector(center) / 1000)
    part = bpy.context.object
    part.name = name
    part.dimensions = Vector(size) / 1000
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    part.data.materials.append(mat)
    bevel = part.modifiers.new("Edge radius", "BEVEL")
    bevel.width, bevel.segments = radius / 1000, 5
    bevel.harden_normals = True
    return part


def cable(points):
    curve = bpy.data.curves.new("USB cable", "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = 0.0021
    curve.bevel_resolution = 4
    curve.materials.append(material("Cable jacket", (0.012, 0.012, 0.015)))
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(len(points) - 1)
    for point, position in zip(spline.bezier_points, points):
        point.co = Vector(position) / 1000
        point.handle_left_type = point.handle_right_type = "AUTO"
    bpy.context.scene.collection.objects.link(bpy.data.objects.new(curve.name, curve))
    return curve


def path_samples(curve):
    points = curve.splines[0].bezier_points
    samples = [points[0].co.copy()]
    for a, b in zip(points, points[1:]):
        samples.extend(interpolate_bezier(a.co, a.handle_right, b.handle_left, b.co, 64)[1:])
    return np.array(samples)
