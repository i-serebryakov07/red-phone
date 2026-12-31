"""VT-4 mechanical fit plate. Dimensions are in millimeters."""

from pathlib import Path

import cadquery as cq

# GOST 8810-81, Figure 1. The VT-4 omits the middle contact row.
column_spacing = 11
pitch = 8.5
slot_width = 3
slot_height = 6.5
key_width = 4.5
key_height = 6.5  # Trial value. Check with the actual key.

width = 32
height = 42
thickness = 2.4
corner_radius = 4
lead_in = 0.4

top = 1.5 * pitch
contacts = [
    (x, y)
    for x in (-column_spacing / 2, column_spacing / 2)
    for y in (top, top - 2 * pitch)
]
key = (0, top - 3 * pitch)

plate = (
    cq.Workplane("XY")
    .box(width, height, thickness, centered=(True, True, False))
    .edges("|Z")
    .fillet(corner_radius)
    .faces(">Z")
    .workplane()
    .pushPoints(contacts)
    .rect(slot_width, slot_height)
    .pushPoints([key])
    .rect(key_width, key_height)
    .cutThruAll()
    .faces(">Z")
    .edges()
    .chamfer(lead_in)
)

if len(plate.solids().vals()) != 1 or not plate.val().isValid():
    raise ValueError("Expected one valid plate")

output = Path(__file__).parent / "out"
output.mkdir(exist_ok=True)
for extension in ("step", "stl"):
    cq.exporters.export(plate, str(output / f"vt4-fit.{extension}"))
