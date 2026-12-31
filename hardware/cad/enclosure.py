"""Two-tone enclosure in mm. Front is -Y. The module models omit wiring."""

import math
from itertools import combinations
from pathlib import Path

import cadquery as cq

import vt4

output = Path(__file__).parent / "out" / "enclosure"
output.mkdir(parents=True, exist_ok=True)
parts = {}  # name: (shape, role)


def block(x, y, z, w, d, h, radius=0):
    part = cq.Workplane().box(w, d, h, centered=(True, True, False))
    if radius:
        part = part.edges("|Z").fillet(radius)
    return part.translate((x, y, z))


def turn(part, angle):
    return part.rotate((0, 0, 0), (0, 0, 1), angle)


def volume(first, second):
    return sum(s.Volume() for s in first.intersect(second).solids().vals())


def add(name, part, role):
    parts[name] = (part, role)


# ---------------------------------------------------------------- outline
half_width = 96
rear = 62
front_low = -76  # Front face at the split line.
height = 60
corner = 14
wall = 3.2
floor = 3
split = 3
tilt = 12
slope = math.tan(math.radians(tilt))
top_chamfer = 2.5
# Countersunk screws with nuts. The owner measured the heads and the nuts.
# The length includes the head.
M3 = dict(d=3, length=10, head=5.3, nut=5.3, nut_h=2.2, clear=3.4, cone=5.9)
M4 = dict(d=4, length=20, head=7.1, nut=6.8, nut_h=2.9, clear=4.4, cone=7.7)



def outline(z, inset):
    front = front_low + (z-split)*slope + inset/math.cos(math.radians(tilt))
    back = rear - inset
    return (cq.Workplane("XY", origin=(0, (front+back)/2, z))
            .rect(2*(half_width-inset), back-front).extrude(.001)
            .edges("|Z").fillet(corner-inset).faces("<Z").wires().val())


def body(z0, z1, inset0, inset1=None):
    inset1 = inset0 if inset1 is None else inset1
    solid = cq.Solid.makeLoft([outline(z0, inset0), outline(z1, inset1)], True)
    return cq.Workplane(obj=solid)


# ---------------------------------------------------------------- screws
def cylinder(x, y, z, diameter, h):
    return cq.Workplane("XY", origin=(x, y, z)).circle(diameter/2).extrude(h)


def screw_hole(size, z0, z1, surface, up=1):
    """Cut a clearance hole and a 90 degree countersink at the surface."""
    depth = (size["cone"]-size["clear"])/2
    cone = cq.Solid.makeCone(size["cone"]/2, size["clear"]/2, depth, (0, 0, surface), (0, 0, -up))
    return cylinder(0, 0, z0, size["clear"], z1-z0).union(cq.Workplane(obj=cone))


def nut_slot(size, z, angle=0):
    """Cut a side slot for a nut above z. The slot opens toward the angle."""
    back = size["nut"]/math.sqrt(3)+.15
    return turn(block(10-back/2, 0, z, 20+back, size["nut"]+.3, size["nut_h"]+.4), angle)


def add_screw(name, size, place, surface, nut_z, up=1):
    """The head sinks into the countersink. It points up or down."""
    top = -(size["cone"]-size["head"])/2
    depth = (size["head"]-size["d"])/2
    part = cq.Workplane(obj=cq.Solid.makeCone(size["head"]/2, size["d"]/2, depth, (0, 0, top), (0, 0, -1)))
    part = part.union(cylinder(0, 0, top-size["length"], size["d"], size["length"]-depth+.01))
    if up < 0:
        part = part.rotate((0, 0, 0), (1, 0, 0), 180)
    nut = cq.Workplane("XY", origin=(0, 0, nut_z+.2)).polygon(6, size["nut"]/math.cos(math.pi/6)).extrude(size["nut_h"])
    nut = nut.cut(cylinder(0, 0, nut_z, size["d"], 5))
    end = surface+up*(top-size["length"])
    if not (end <= nut_z+.2 if up > 0 else end >= nut_z+size["nut_h"]+.2):
        raise ValueError(f"{name} does not fill the nut")
    add(name, place(part.translate((0, 0, surface))), "steel")
    add(name.replace("screw", "nut"), place(nut), "steel")


# ---------------------------------------------------------------- clamp
# Four screwed clamps hold the fascia. The post is lower than the clamp, so
# the screw always loads the hood. +X points at the clamped edge.
clamp_width = 6.4
clamp_height = 3.8
clamp_rise = 4  # Space for the nut in the fascia post.
post_size = 8
relief = .3
gap = .3


def clamp():
    # The origin is the screw axis at the top of the clamped edge.
    end = post_size/2+gap+2.8
    part = block((end-post_size/2-1.6)/2, 0, clamp_rise, end+post_size/2+1.6, clamp_width, clamp_height)
    part = part.union(block(end-1.35, 0, 0, 2.7, clamp_width, clamp_rise+.5))
    part = part.union(block(-post_size/2-.9, 0, clamp_rise-1.8, 1.4, clamp_width, 2))
    part = part.faces(">Z").edges().chamfer(.5)
    return part.cut(screw_hole(M3, 0, 20, clamp_rise+clamp_height))


clamp_part = clamp()
clamp_count = 0


def place_clamp(name, x, y, z, angle, move):
    global clamp_count
    clamp_count += 1

    def place(part):
        return move(turn(part, angle).translate((x, y, z)))
    add(f"{name}_clamp_{clamp_count}", place(clamp_part), "clamp")
    add_screw(f"{name}_screw_{clamp_count}", M3, place, clamp_rise+clamp_height, fascia_nut-z)


def across(points, x0, x1):
    """Extrude a Y-Z profile along X."""
    return cq.Workplane("YZ", origin=(x0, 0, 0)).polyline(points).close().extrude(x1-x0)


# ---------------------------------------------------------------- key
# A sliding wedge holds each edge of the boards and the LCD. The user loads it from the board
# side, retracts it and pushes it back over the board. The sloped underside
# presses the board down and removes the play. It prints on its side.
key_post = 5.5
key_width = 4.4
key_edge_h = 2.0  # Height at the board edge.
key_slope = math.tan(math.radians(6))
key_tip, key_back = 2.4, -7.8
key_full = key_edge_h+2.5*key_slope
key_floor = key_edge_h-key_full-.2


def make_key():
    # The origin is on the board edge at the top of the board. +X points at the board.
    top = key_edge_h
    part = cq.Workplane("XZ", origin=(0, key_width/2, 0)).polyline([
        (key_tip, key_tip*key_slope), (-2.5, -2.5*key_slope), (key_back, -2.5*key_slope),
        (key_back, top), (key_back+.9, top), (key_back+.9, top-.7), (key_back+1.9, top-.7),
        (key_back+1.9, top), (key_tip-.4, top), (key_tip, top-.4)]).close().extrude(key_width)
    return part


key_part = make_key()
board_keys = {}  # name: (part, unit vector toward the board, board)


def place_key(name, x, y, z, angle, move=lambda p: p):
    label = f"{name}_key_{len(board_keys)+1}"
    rad = math.radians(angle)
    part = move(turn(key_part, angle).translate((x, y, z)))
    board_keys[label] = (part, (math.cos(rad), math.sin(rad)), name)
    add(label, part, "clamp")


# ---------------------------------------------------------------- hood
hood = body(split, height-top_chamfer, 0).union(body(height-top_chamfer, height, 0, top_chamfer))
hood = hood.cut(body(split-1, height-wall, wall))
# The rear corners thin to the thickness of the rear wall. Both faces
# are flush, so the plug body can touch the wall.
hood = hood.cut(block(0, 54.6, split-1, 172, 10, height-wall-split+1))
# The rear wall belongs to the base. The opening runs to the lower edge.
panel_half = 80
panel_top = 50.5
hood = hood.cut(block(0, rear, 0, 2*panel_half+.6, 12, panel_top+.3))

# Columns touch the walls. The hood rests on its rim, not on the columns.
columns = [(-88.3, -55), (88.3, -55), (-88.3, 50), (88.3, 40)]
column_foot = 6.4
hood_nut = 14
column_top = height-top_chamfer-.2
inside = body(split-1, column_top, 1)
for x, y in columns:
    side = math.copysign(1, x)
    post = cq.Workplane("XY", origin=(x, y, column_foot)).circle(5.4).extrude(column_top-column_foot)
    post = post.union(block(x+side*4, y, column_foot, 8, 5, column_top-column_foot))
    if y < 0:
        post = post.union(block(x, y-5, column_foot, 5, 10, column_top-column_foot))
    hood = hood.union(post.intersect(inside))
    hood = hood.cut(cylinder(x, y, column_foot-1, M4["clear"], 20))
    hood = hood.cut(nut_slot(M4, hood_nut, 90*(1+side)).translate((x, y, 0)))

# ---------------------------------------------------------------- base
# The dark foot sits behind the hood face. The shadow hides the joint.
base = body(0, floor, 2.8, 2)
lip = body(floor-.5, floor+5, wall+.25).cut(body(floor-1, floor+6, wall+2.25))
panel_in = 59.6
base = base.union(lip.cut(block(0, panel_in-2, floor, 160, 6, 9)))
# The lower LCD posts pass through two gaps in the lip.
for side in (-1, 1):
    base = base.cut(block(side*44.4, -68, floor, 12, 16, 9))
# Clear the hood columns above the floor.
for x, y in columns:
    side = math.copysign(1, x)
    base = base.cut(block(x+side*3, y, floor, 18.4, 12.4, 20))
    if y < 0:
        base = base.cut(block(x, y-8, floor, 8, 16, 20))
base = base.cut(block(0, 65, floor, 2*panel_half, 8, 80))
base = base.union(block(0, panel_in+1.2, 0, 2*panel_half, 2.4, panel_top))
# An inner flange covers the gap around the rear wall.
flange = block(0, panel_in-1.1, floor, 2*panel_half+7, 2.2, panel_top+3-floor)
flange = flange.cut(block(0, panel_in-1.1, floor-1, 2*panel_half-4, 3, panel_top-3-floor+1))
base = base.union(flange.intersect(body(floor, height-wall-.4, 2.4+.3)))
# A 45 degree slope below the top of the flange prints without support.
base = base.union(across([(panel_in+.5, panel_top-6), (panel_in, panel_top-5.6), (panel_in-2.2, panel_top-3),
                          (panel_in-2.2, panel_top-2.5), (panel_in+.5, panel_top-2.5)], -panel_half, panel_half))


def key_window(top):
    """Cut the window for a key. The origin is on the edge."""
    return block(-gap-key_post/2, 0, top+key_floor, key_post+1, key_width+.5, key_edge_h-key_floor)


def pedestal(x, y, angle, top, thickness=1.6, clamped=True, ledge=2.5, width=None):
    """Support an edge and stop it sideways. The origin is on the edge.

    A ledge of -gap leaves only the post.
    """
    global base
    rise = top - floor
    depth = key_post if clamped else post_size
    width = width or (10 if clamped else 8)
    above = key_edge_h+2.4 if clamped else -relief
    middle = (ledge-gap-depth)/2
    stop = block(-gap-depth/2, 0, floor-.5, depth, width, rise+.5+thickness+above)
    part = block(middle, 0, floor-.5, ledge+gap+depth, 5 if clamped else width, rise+.5).union(stop)
    # A flared foot spreads the load into the floor.
    flare = cq.Workplane("XY", origin=(middle, 0, floor-.2)).rect(
        ledge+gap+depth+3, width+3).workplane(offset=2.5).rect(ledge+gap+depth, width).loft()
    part = part.union(flare)
    if clamped:
        part = part.cut(key_window(top+thickness))
    base = base.union(turn(part, angle).translate((x, y, 0)))


# ---------------------------------------------------------------- boards
seat_z = 10
pcb = 1.6
line_x, line_y = 0, 3
bridge_x, bridge_y = 60, -26
boost_x, boost_y = -64, -16
# The ESP32 measures about 51.3 mm. The model adds 0.3 mm for the longest board.
usb, esp_rear, esp_length = 60.2, 59.3, 51.6
esp_y = esp_rear-esp_length/2
esp_front = esp_rear-esp_length


def hold(name, x, y, angle, **options):
    pedestal(x, y, angle, seat_z, **options)
    place_key(name, x, y, seat_z+pcb, angle)


add("Line_board", block(line_x, line_y, seat_z, 70, 90, pcb, 2), "board")
add("L298N", block(bridge_x, bridge_y, seat_z, 44, 44, pcb, 2), "red_board")
add("XL6009", block(boost_x, boost_y, seat_z, 23, 49, pcb, 1), "red_board")
add("ESP32", block(usb, esp_y, seat_z, 29, esp_length, pcb, 2), "dark")
for i in (-1, 1):
    for j in (-1, 1):
        hold("Line_board", line_x+i*29, line_y+j*45, -90*j)
        # Narrow posts near the corners clear the terminal wires and the pins.
        hold("L298N", bridge_x+i*18.8, bridge_y+j*22, -90*j, width=7.4)
    # The USB end tucks below two ledges of the rear wall. The supports stay
    # between the solder joints of the headers and the ends of the board.
    pedestal(usb+i*14.5, esp_front+1.5, 90*(1+i), seat_z, clamped=False, ledge=4, width=6)
    pedestal(usb+i*14.5, esp_rear-4.4, 90*(1+i), seat_z, clamped=False, width=6)
    ledge_z = seat_z+pcb+.05
    base = base.union(across([(panel_in+.5, ledge_z-.3), (esp_rear, ledge_z), (esp_rear-2.4, ledge_z+2.4),
                              (esp_rear-2.4, ledge_z+4), (panel_in+.5, ledge_z+4)],
                             usb+i*11.7-2.5, usb+i*11.7+2.5))
    # The two mounting rings lie on a diagonal. The plain supports stay
    # clear of the corner terminals. A half turn gives the same pattern.
    hold("XL6009", boost_x+i*11.5, boost_y+i*16.8, 90*(1+i))
    pedestal(boost_x-i*11.5, boost_y+i*12, 90*(1-i), seat_z, clamped=False, ledge=1.8)

# One key holds the antenna end, away from the headers. Its post takes the push
# of the USB plug. It has no ledge because the radio module is below the board.
# The offset keeps it clear of the L298N terminals.
hold("ESP32", usb-4.6, esp_front, 90, ledge=-gap)

# Tie points for the jumper bundles.
for x, y, angle in ((-42, 20, 0), (16, -53, 90), (-42, -44, 0)):
    anchor = block(0, 0, floor-.2, 5, 9, 5.2, .5).cut(block(0, 0, floor+1.2, 6, 4, 2))
    base = base.union(turn(anchor, angle).translate((x, y, 0)))

# ---------------------------------------------------------------- VT-4 socket
# The slots and contact pockets keep the tested geometry of station.py.
socket_x, socket_z = -61.5, 26
face = vt4.plate.rotate((0, 0, 0), (0, 0, 1), -90)
slots = block(0, 0, 0, 36, 24, vt4.thickness).cut(face).rotate((0, 0, 0), (1, 0, 0), -90)
base = base.cut(slots.translate((socket_x, panel_in, socket_z)))
line_z = socket_z+vt4.column_spacing/2
la = socket_x+vt4.top
lb = la-2*vt4.pitch
mid = (la+lb)/2
mouth, depth, seat = 56.3, 14, 26
back = mouth-depth
insert = block(mid, mouth-depth/2, seat, 30, depth, 37.4-seat)
key_x = socket_x+vt4.key[1]
key_space = block(key_x, 51, 23.3, 7.4, 24, 5.4)
insert = insert.cut(key_space)
key_edge, guide_edge, right_edge = key_x-3.7, mid-15.3, mid+18.3
rib_edge = key_edge-3
frame = block((rib_edge+right_edge)/2, 48, floor-.5, right_edge-rib_edge, 24, seat-floor+.5)
frame = frame.union(block(mid+16.8, 48, seat, 3, 24, 11.4))
rib = cq.Workplane("XZ", origin=(0, 60, 0)).polyline([
    (rib_edge, seat), (key_edge, seat), (key_edge, 28.7),
    (guide_edge, 28.7+guide_edge-key_edge), (guide_edge, 37.4), (rib_edge, 37.4)
]).close().extrude(24)
frame = frame.union(rib)
stop = block(mid, back-3.3, seat, 30.6, 6, 11.4)
for x in (la, lb):
    stop = stop.cut(block(x, back-3.3, line_z-4, 8, 8, 12))
frame = frame.union(stop)
# Screw posts hold the insert down. The strap closes on the insert first.
strap_y = 40
strap_nut = 32.2
strap_posts = (rib_edge-3.4, right_edge+.4)
for x, w in zip(strap_posts, (7.6, 6.8)):
    frame = frame.union(block(x, strap_y, floor-.5, w, 8, 37.1-floor+.5))
frame = frame.cut(key_space)
for x in (la, lb):
    frame = frame.cut(block(x, 51, socket_z-vt4.column_spacing/2-2, 8, 24, 4))
liner = block(mid, 58.2, seat, 30.6, 3.2, 11.4)
for x in (la, lb):
    liner = liner.cut(block(x, 58, line_z-1, 6.5, 5, 2))
# Slope two small ledges beside the key slot.
wedge = cq.Workplane("XZ", origin=(0, 59.6, 0)).polyline([
    (guide_edge-.2, 28.6), (key_x+3.7, 28.6), (key_x+3.7, 28.7), (guide_edge-.2, 30.9)]).close().extrude(24)
base = base.union(frame.cut(wedge.intersect(stop))).union(liner.cut(key_space).cut(wedge))
for x in strap_posts:
    base = base.cut(cylinder(x, strap_y, 29, M3["clear"], 11))
    base = base.cut(nut_slot(M3, strap_nut, 180 if x < mid else 0).translate((x, strap_y, 0)))

head_w, head_h, head_l = 8, 3.2, 10
for label, x in (("LA", la), ("LB", lb)):
    bore = cq.Workplane("XZ", origin=(x, mouth+1, line_z)).circle(3.1).extrude(depth+2)
    recess = block(x, mouth-head_l/2, line_z-head_h/2-.4, head_w+.8, head_l+.6, head_h+.8)
    insert = insert.cut(bore).cut(recess).cut(block(x, mouth-depth/2, line_z-1, 6.5, depth+2, 2))
    add(label+"_head", block(x, mouth-head_l/2, line_z-head_h/2, head_w, head_l, head_h), "steel")
    tail = cq.Solid.makeCone(2.5, 3.5, 28, (x, mouth-head_l, line_z), (0, -1, 0))
    add(label+"_sleeve", cq.Workplane(obj=tail), "sleeve")
lower = insert.intersect(block(mid, 52, seat, 32, 18, line_z-seat))
upper = insert.intersect(block(mid, 52, line_z, 32, 18, 30))
left, right = strap_posts[0]-3.6, strap_posts[1]+3.2
strap = block((left+right)/2, 40, 37.4, right-left, 8, 3.6).union(block(mid, 48.15, 37.4, 30, 16.3, 3.6))
for x in strap_posts:
    strap = strap.cut(screw_hole(M3, 30, 50, 41).translate((x, strap_y, 0)))
    add_screw(f"Strap_screw_{x:.0f}", M3, lambda p, x=x: p.translate((x, strap_y, 0)), 41, strap_nut)
upper = upper.union(strap)
add("Contact_seat", lower, "clamp")
add("Contact_cover", upper, "clamp")

# ---------------------------------------------------------------- rear openings
sw_x, sw_z = 23, 27
base = base.cut(block(sw_x, 61, sw_z-6.75, 8.5, 6, 13.5))  # Tested fit.
port_z = seat_z-2
base = base.cut(block(usb, 61, port_z-3.2, 12, 8, 6.4))
add("Switch_rim", block(sw_x, 62.6, sw_z-7.5, 10, 1.2, 15), "dark")
add("Switch_rocker", block(sw_x, 64.6, sw_z-6, 8, 2.8, 12), "dark")
add("Switch_body", block(sw_x, 57.5, sw_z-6.5, 8, 9, 13), "dark")
add("Switch_wires", block(sw_x, 44, sw_z-7, 10, 18, 14), "space")

# Gussets brace the rear wall between the openings.
for x in (-20, 0, 35.7):
    base = base.union(cq.Workplane("YZ", origin=(x-1.2, 0, 0)).polyline([
        (panel_in+.5, floor-.5), (54.5, floor-.5), (57.2, 44), (panel_in+.5, 46)]).close().extrude(2.4))

# Keep ribs and flared feet behind the rear corners of the hood.
for side in (-1, 1):
    base = base.cut(block(side*(panel_half+5), panel_in+4.7, floor, 10, 10, 60))
# Screw seats for the hood.
for x, y in columns:
    boss = cq.Workplane("XY", origin=(x, y, floor-.5)).circle(5.6).extrude(3.5)
    base = base.union(boss.intersect(body(floor-.5, floor+4, wall+.25)))
    base = base.cut(screw_hole(M4, -1, 11, .6, -1).translate((x, y, 0)))
    base = base.cut(cylinder(x, y, -1, M4["cone"], 1.6))
    add_screw(f"Hood_screw_{x}_{y}", M4, lambda p, x=x, y=y: p.translate((x, y, 0)), .6, hood_nut, -1)

# Air enters below the L298N and leaves through the top.
base = base.cut(cq.Workplane("XY", origin=(0, 0, -1)).pushPoints(
    [(bridge_x+5*i, bridge_y) for i in range(-2, 3)]).slot2D(30, 2.6, 90).extrude(6))
hood = hood.cut(cq.Workplane("XY", origin=(0, 0, height-wall-2)).pushPoints(
    [(bridge_x+5*i, bridge_y+4) for i in range(-4, 5)]).slot2D(54, 2.4, 90).extrude(8))

# ---------------------------------------------------------------- fascia
# Local +X is right, +Y points down and +Z points into the case.
skin = 3.2
recess_depth = .8
face_z = 29.8
face_y = front_low+(face_z-split)*slope
fascia_w, fascia_h = 160, 46


def installed(part):
    part = part.rotate((0, 0, 0), (1, 0, 0), -90).rotate((0, 0, 0), (1, 0, 0), -tilt)
    a = math.radians(tilt)
    d = recess_depth-skin
    return part.translate((0, face_y+d*math.cos(a), face_z-d*math.sin(a)))


back_face = skin+wall-recess_depth  # Inner face of the hood in local Z.
fascia = block(0, 0, 0, fascia_w, fascia_h, skin, 6).faces("<Z").edges().chamfer(.8)
window = cq.Workplane("XY", origin=(0, 0, -.01)).rect(69.6, 19.6).workplane(offset=skin-.8).rect(67, 17).loft()
fascia = fascia.cut(window).cut(block(0, 0, -1, 67, 17, 6, .8))
hood = hood.cut(installed(block(0, 0, skin-12, fascia_w+.6, fascia_h+.6, 12, 6.3)))
opening = block(-10.4, 0, skin-1, 120.8, 40.8, 12, 2)
hood = hood.cut(installed(opening))
# The mounted LCD posts pass through these notches.
hood = hood.cut(installed(block(0, 0, skin-1, 98, 44, 12, 1).cut(block(0, 0, skin-2, 78, 50, 14))))


fascia_nut = 4.3


def fascia_post():
    """Post with its origin on the screw axis. The nut enters from the side."""
    top = back_face+clamp_rise-relief
    post = block(0, 0, skin-.5, post_size, 8, top-skin+.5)
    return post.cut(cylinder(0, 0, 2, M3["clear"], 20)).cut(nut_slot(M3, fascia_nut, 180))


lcd_front = skin+8.3
lcd_w, lcd_h = 79.9, 35.8  # Effective size from the previous travel test.
gap_lcd = .1
lcd_key_y = 17.4  # Clear of the cable.
add("LCD_board", installed(block(0, 0, lcd_front, lcd_w, lcd_h, pcb)), "lcd_board")
add("LCD_bezel", installed(block(0, 0, lcd_front-8, 71, 24, 8, 1).cut(block(0, 0, 3, 65, 15, 2))), "dark")
add("LCD_glass", installed(block(0, 0, 3.7, 65, 15, 1.3)), "glass")
add("LCD_I2C", installed(block(-13, -8, lcd_front+pcb, 44, 20, 3)), "dark")
add("LCD_contrast", installed(block(-25, -8, lcd_front+pcb+3, 8, 8, 8)), "blue")
add("LCD_cable", installed(block(-45, -7.5, lcd_front+pcb+1, 19, 11, 8)), "space")
for i in (-1, 1):
    for j in (-1, 1):
        edge = i*(lcd_w/2+gap_lcd)
        # The stop touches the board edge at the LCD, so remove its gap.
        top = lcd_front+pcb
        post = block(-(key_post+gap)/2, 0, skin-.5, key_post+gap, 8.5, top+key_edge_h+2.4-skin+.5)
        post = post.cut(key_window(top)).union(block(1, 0, skin-.5, 4.6, 6, lcd_front-skin+.5))
        angle = 90*(1+i)
        fascia = fascia.union(turn(post, angle).translate((edge, j*lcd_key_y, 0)))
        # The keys pass above these guides.
        fascia = fascia.union(block(i*37.6, j*(lcd_h/2+gap_lcd+.8), skin-.5, 4, 1.6, top+key_floor-.1-skin+.5))
        fascia = fascia.union(block(i*39, j*17, skin-.5, 4, 3.4, lcd_front-skin+.5))
        place_key("LCD_board", i*lcd_w/2, j*lcd_key_y, top, angle, installed)

# Screwed clamps pull the fascia into the recess.
fascia_points = [(-74.4, -14, 90), (-74.4, 14, -90), (74.4, -14, 90), (74.4, 14, -90)]
for x, y, angle in fascia_points:
    fascia = fascia.union(turn(fascia_post(), angle).translate((x, y, 0)))
    # Keep the slot and the screw hole open through the fascia.
    fascia = fascia.cut(cylinder(x, y, 2, M3["clear"], 3))
    # The clamp grips the hood beside this square opening.
    hood = hood.cut(installed(turn(block(-1.1, 0, skin-1, post_size+2.8, 8.6, 12), angle).translate((x, y, 0))))
    place_clamp("Fascia", x, y, back_face, angle, installed)

# Button. A sliding wedge carries the press force behind the body.
bx, by = -61, 0
body_front, body_depth, travel = 6.6, 3, .7
fascia = fascia.cut(cq.Workplane("XY", origin=(bx, by, -1)).circle(5.1).extrude(6))
cap = cq.Workplane("XY", origin=(bx, by, -2.6)).circle(4.9).extrude(6.1).edges("<Z").fillet(.8)
cap = cap.union(cq.Workplane("XY", origin=(bx, by, 3.5)).circle(6).extrude(1.2))
cap = cap.cut(block(bx, by, body_front-4, 4.4, 4.4, 4))
add("Button_cap", installed(cap), "cap")
button = block(bx, by, body_front, 12, 12, body_depth, .5)
add("Button_body", installed(button), "dark")
add("Button_post", installed(block(bx, by, body_front-4, 4, 4, 4)), "dark")
body_back = body_front+body_depth
# The flat side of the wedge presses on the body. The sloped side runs below
# two rigid roofs. The wedge enters from the top, so gravity cannot free it.
bar_slope = math.tan(math.radians(3))
bar_in, bar_out, bar_h, bar_w = 6.3, 11.5, 3, 5


def bar_profile(y0, y1, z0, w):
    """Extrude the space between z0 and the sloped roof."""
    points = [(y0, z0), (y1, z0), (y1, bar_h-y1*bar_slope), (y0, bar_h-y0*bar_slope)]
    return across(points, -w/2, w/2).translate((bx, by, body_back))


bar = bar_profile(-17.5, 14.5, 0, bar_w).cut(block(bx, by-15.8, body_back+bar_h, bar_w+1, 1.4, 2))
for j in (-1, 1):
    post = block(bx, by+j*(bar_in+bar_out)/2, skin-.5, bar_w+5, bar_out-bar_in, body_back+bar_h+3-skin+.5)
    post = post.cut(bar_profile(-20, 20, -.3, bar_w+.5))
    fascia = fascia.union(post)
    for i in (-1, 1):
        fascia = fascia.union(block(bx+i*5.6, by+j*5.6, skin-.5, 1.8, 1.8, body_front-skin+.5))
        fascia = fascia.union(block(bx+i*7.2, by+j*5.2, skin-.5, 1.6, 2.6, body_front+2-skin+.5))
        add(f"Leg_{i}_{j}", installed(block(bx+i*5.2, by+j*3, body_back, .8, 1, 6)), "steel")
add("Button_bar", installed(bar), "clamp")
for step in (0, travel):
    if volume(cap.translate((0, 0, step)), fascia.union(button)) > .001:
        raise ValueError("Button cap binds")

add("Base", base, "base")
add("Hood", hood, "hood")
add("Fascia", installed(fascia), "fascia")

# ---------------------------------------------------------------- module envelopes
low = seat_z+pcb
add("Line_parts", block(line_x, line_y, low, 60, 76, 16), "space")
for turned in (0, 180):
    def bridge(part):
        return turn(part, turned).translate((bridge_x, bridge_y, 0))
    add(f"Heatsink_{turned}", bridge(block(0, -14, low, 23, 18, 28.4)), "dark")
    add(f"Terminals_{turned}", bridge(block(7.7, 17.9, low, 15.3, 7.6, 10)), "blue")
    add(f"Terminal_wires_{turned}", bridge(block(7.7, 26, low+1.5, 13.2, 8.4, 3)), "space")
    add(f"Control_{turned}", bridge(block(-8.5, 19.3, low, 15.4, 2.6, 18)), "dark")
    add(f"Control_solder_{turned}", bridge(block(-8.5, 19.3, seat_z-1.2, 14.2, 1.5, 1.2)), "steel")
add("XL6009_parts", block(boost_x, boost_y, low, 15, 46, 12), "space")
for turned in (-1, 1):
    add(f"Trim_{turned}", block(boost_x+turned*8, boost_y+turned*9, low, 6, 9, 9), "blue")
add("Shield", block(usb, esp_y-12.5, seat_z-3, 19.2, 26, 3), "steel")
# The photos give 6.1 mm from the antenna edge to the first pin and 9.6 mm from
# the last pin to the USB edge. The blocks include the travel of the board.
pin_front, pin_rear = esp_front-gap+6.1, panel_in-9.6
pin_y, pin_span = (pin_front+pin_rear)/2, pin_rear-pin_front
for i in (-1, 1):
    add(f"ESP32_button_{i}", block(usb+i*8, esp_rear-3, seat_z-4, 5, 6, 4), "dark")
    add(f"Header_{i}", block(usb+i*12.7, pin_y, low, 2.6, pin_span+2.6, 16.5), "dark")
    add(f"Header_solder_{i}", block(usb+i*12.7, pin_y, seat_z-1.2, 1.5, pin_span+1.5, 1.2), "steel")
add("USB_C", block(usb, esp_rear-2, seat_z-4, 10, 8, 4, 1), "steel")

# ---------------------------------------------------------------- checks
for name, (part, _) in parts.items():
    if not part.val().isValid():
        raise ValueError(f"Invalid {name}")
for name, part in (("base", base), ("hood", hood), ("fascia", fascia)):
    if len(part.solids().vals()) != 1:
        raise ValueError((name, [round(s.Volume(), 1) for s in part.solids().vals()]))


def overlaps(first, second, limit=.01):
    found = []
    boxes = {n: p.val().BoundingBox() for n, p in {**first, **second}.items()}
    pairs = combinations(first, 2) if first is second else ((a, b) for a in first for b in second)
    for a, b in pairs:
        u, v = boxes[a], boxes[b]
        if (u.xmax <= v.xmin or v.xmax <= u.xmin or u.ymax <= v.ymin or v.ymax <= u.ymin
                or u.zmax <= v.zmin or v.zmax <= u.zmin):
            continue
        size = volume(first[a], second[b])
        if size > limit:
            found.append((a, b, round(size, 2)))
    return found


# The module envelopes cover both orientations.
solid = {n: p for n, (p, _) in parts.items()}
envelopes = {n for n, (_, role) in parts.items() if role == "space" or n.endswith(("_0", "_180"))
             or n.startswith("Trim")}
found = [f for f in overlaps(solid, solid)
         if not {f[0], f[1]} <= envelopes]
if found:
    raise ValueError(found)

# The hood carries the fascia, the LCD and the button during assembly.
moving = {n: p for n, p in solid.items()
          if n.startswith(("Hood", "Fascia", "LCD", "Button", "Leg")) and not n.startswith("Hood_screw")}
fixed = {n: p for n, p in solid.items() if n not in moving and not n.startswith("Hood_screw")}

# Each key loads through an empty base or fascia and retracts clear of its board.
# The user moves the keys while the hood is off.
# Its wedge must meet the board before the key reaches another part.
faults = []
fascia_part = solid["Fascia"]
bar_axis = math.radians(tilt)
for step in (-3, -2, -1, 1, 2, 3):
    shifted = solid["Button_bar"].translate((0, step*math.sin(bar_axis)*-1, step*math.cos(bar_axis)*-1))
    found = overlaps({"Button_bar": shifted}, {n: p for n, p in solid.items() if n != "Button_bar"})
    if step < 0 and found or step > 0 and [f[1] for f in found] != ["Fascia"]:
        faults.append(("Button bar", step, found))
for name, (part, (dx, dy), board) in board_keys.items():
    def moved(step):
        return part.translate((step*dx, step*dy, 0))
    others = {n: p for n, p in solid.items() if n not in (name, board)}
    mount, near = (fascia_part, moving) if board == "LCD_board" else (base, fixed)
    found = overlaps({name: moved(-key_tip-gap)}, {n: p for n, p in near.items() if n not in (name, "Hood")})
    if found:
        faults.append((name, "cannot retract", found))
    if volume(moved(.5), solid[board]) < .03:
        faults.append((name, "does not press the board"))
    found = overlaps({name: moved(1.4)}, others)
    if found:
        faults.append((name, "has no reserve", found))
    if any(volume(moved(step), mount) > .01 for step in range(2, 14, 2)):
        faults.append((name, "cannot load"))
if faults:
    raise ValueError(faults)

for lift in (.5, 1, 2, 4, 8, 16, 24, 32, 40, 48):
    found = overlaps({n: p.translate((0, 0, lift)) for n, p in moving.items()}, fixed)
    if found:
        raise ValueError((lift, found))

# ---------------------------------------------------------------- exports
small = [clamp_part.rotate((0, 0, 0), (1, 0, 0), 180).translate((16*(n % 6), 10*(n//6), clamp_rise+clamp_height))
         for n in range(clamp_count)]


def key_print(n):
    return key_part.rotate((0, 0, 0), (1, 0, 0), 90).translate((15*(n % 4), 8*(n//4), key_width/2))


key_count = 18  # The final print includes the spare keys.
prints = {
    "hood": hood.rotate((0, 0, 0), (1, 0, 0), 180).translate((0, 0, height)),
    "base": base,
    "fascia": fascia,
    "cap": cap.rotate((0, 0, 0), (1, 0, 0), 180).translate((-bx, by, 4.7)),
    "bar": bar.translate((-bx, 0, -body_back)).rotate((0, 0, 0), (0, 1, 0), 90).translate((0, 0, bar_w/2)),
    "contact-seat": lower.translate((-mid, -48, -seat)),
    "contact-cover": upper.rotate((0, 0, 0), (1, 0, 0), 180).translate((-mid, 48, 41)),
    "keys": cq.Workplane(obj=cq.Compound.makeCompound([key_print(n).val() for n in range(key_count)])),
    "clamps": cq.Workplane(obj=cq.Compound.makeCompound([c.val() for c in small])),
}
# Samples cut from the real parts test each joint before the complete print.
corner_cut = block(67, -38, -5, 62, 84.6, 27)
socket_cut = block(-61, 50, -5, 50, 36, 80)
samples = {
    "sample-button": fascia.intersect(block(-62, 0, -1, 32, 50, 30)),
    "sample-keys": cq.Workplane(obj=cq.Compound.makeCompound([key_print(n).val() for n in range(6)])),
    "sample-base-corner": base.intersect(corner_cut),
    "sample-base-joint": base.intersect(block(81, -58, -5, 34, 48, 27)),
    "sample-hood-corner": hood.intersect(block(76, -40, -5, 44, 80, 33)).rotate((0, 0, 0), (1, 0, 0), 180).translate((0, 0, 28)),
    "sample-socket": base.intersect(socket_cut),
}
for name, part in samples.items():
    if name != "sample-keys" and len(part.solids().vals()) != 1:
        raise ValueError((name, [round(s.Volume(), 1) for s in part.solids().vals()]))


if __name__ == "__main__":
    for name, part in {**prints, **samples}.items():
        cq.exporters.export(part, str(output / f"{name}.stl"))
        box = part.val().BoundingBox()
        print(f"{name:14} {box.xlen:6.1f} {box.ylen:6.1f} {box.zlen:5.1f}  {part.val().Volume()/1000:6.1f} cm3")
    assembly = cq.Assembly(name="Enclosure")
    for name, (part, _) in parts.items():
        assembly.add(part, name=name)
    assembly.export(str(output / "enclosure.step"))
    print("screws", sum("_screw_" in n for n in parts), "nuts", sum("_nut_" in n for n in parts))
    print("keys", len(board_keys), "clamps", clamp_count)
