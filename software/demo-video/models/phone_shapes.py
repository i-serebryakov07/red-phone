"""Shapes of the VEF TAp-01LX parts as signed distance functions, in millimeters.

X points right, Y points to the rear and Z points up. The feet stand on Z = 0.
The photos give the proportions. The scale comes from the MacBook lid below the phone.
"""

import numpy as np
from scipy.interpolate import CubicSpline
from skimage.measure import marching_cubes

SLOPE = 0.1588  # keypad deck, rise over run
SEAM_Z = 40.0
BASE_Z = 9.5  # underside of the case, above the feet
CRADLE_Y = 80.0  # center line of the handset on the cradle
HANDSET_Z = 72.0  # height of the seam at the handset ends
HOOK_X = 67.0
KEY_PITCH = (20.8, 18.8)
KEYPAD_Y = 1.65
_deck = CubicSpline([52, 66, 80, 93, 107, 115, 118], [75.0, 74.2, 71.4, 68.5, 65.9, 61.8, 59.6],
                    bc_type=((1, 0.03), (2, 0)))

_crest = CubicSpline([40, 52], [61.9 + 75.5 * SLOPE, 75.0], bc_type=((1, SLOPE), (1, 0.03)))


def step(v, a, b):
    t = np.clip((v - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def both(r, a, b):
    """Intersect two shapes. Round the outer edge with radius r."""
    return (np.minimum(np.maximum(a, b) + r, 0)
            + np.hypot(np.maximum(a + r, 0), np.maximum(b + r, 0)) - r)


def join(r, a, b):
    return -both(r, -a, -b)


def cut(r, a, b):
    return both(r, a, -b)


def box2(u, v, hu, hv, r):
    a, b = np.abs(u) - hu + r, np.abs(v) - hv + r
    return np.hypot(np.maximum(a, 0), np.maximum(b, 0)) + np.minimum(np.maximum(a, b), 0) - r


def deck_z(y):
    """Height of the top surface on the center line."""
    ramp = 61.9 + (y + 35.5) * SLOPE
    # Blend the straight keypad deck into the crest.
    return np.where(y < 40, ramp, np.where(y < 52, _crest(np.clip(y, 40, 52)), _deck(np.clip(y, 52, 118))))


WINDOW_SLOPE = float(deck_z(np.float64(108.7)) - deck_z(np.float64(93.3))) / 15.4


def window_z(y):
    """Plane of the window cover, flush with both edges of its pocket."""
    return deck_z(np.float64(93.3)) + (y - 93.3) * WINDOW_SLOPE


def deck(x, y):
    return deck_z(y) - (6 + 1.5 * step(y, 50, 90) - 4 * step(y, 95, 114)) * (x / 102) ** 2


def front_y(x, z):
    return -50 + 3.6 * (x / 90) ** 2 + 0.2 * np.maximum(z - SEAM_Z, 0) + 0.68 * np.maximum(31 - z, 0)


def side_x(y, z):
    seam = np.interp(y, [-50, 0, 51, 115], [97, 99.5, 102, 102])
    lean = np.interp(y, [-50, -25, 7, 51], [0.27, 0.24, 0.1, 0.01])
    return seam - lean * np.maximum(z - SEAM_Z, 0) - 0.5 * np.maximum(31 - z, 0) * (1 - 0.35 * step(y, 95, 112))


def body(x, y, z):
    ax = np.abs(x)
    walls = both(13, ax - side_x(y, z), front_y(x, z) - y)
    walls = both(5 + 9 * np.clip((40 - z) / 30, 0, 1), walls, y - (117 - 2.6 * (x / 100) ** 2 - 0.04 * np.maximum(z - 10, 0)))
    d = both(4.4, walls, (z - deck(x, y)) * 0.985)
    ribs = (box2(x, y - 39, 76, 38, 3) < 0) | (box2(x, y - 97, 58, 6, 2) < 0) | (box2(x, y + 19, 57, 5, 2) < 0)
    d = both(1.2, d, BASE_Z + ribs * 0.35 * (1 + np.cos(np.pi * y)) - z)
    # Cradle wells
    flare = 0.1 * np.maximum(z - 60, 0)
    plan = box2(ax - 149.6, y - 79.4, 100 + flare, 28.0 + flare, 22)
    floor = 60.2 - 0.27 * (ax - 50)
    d = cut(2.6, d, both(6, plan, floor - z))
    # Finger recess and the facet above it
    u = np.clip(np.abs(x) / 37.5, 0, 1)
    low = 28 * np.maximum(1 - u ** 2.6, 1e-3) ** (1 / 2.6)
    drop = np.clip((54 - z) / low, 0, 1)
    arc = (np.abs(x / 37.5) ** 2.6 + np.abs(np.minimum(z - 54, 0) / 28) ** 2.6) ** (1 / 2.6)
    recess = both(1.5, (arc - 1) * 24, z - 54)
    d = cut(0.8, d, both(3, recess, (114.6 - 14.5 * (1 - drop ** 2.4) * (1 - 0.35 * u ** 4) - y) * 0.7))
    out = (y - 114.6) * 0.889 + (z - 61.8) * 0.458
    d = cut(0.5, d, x * x / 480 - 2.9 - out)
    # Pockets for the name window, keypad and hooks
    d = cut(0.5, d, both(0.6, box2(x, y - 101, 26.7, 8.0, 0.6), window_z(y) - 2.4 - z))
    d = cut(0.6, d, both(0.8, np.hypot(x / 1.6, y - 93.2) - 4.2, deck_z(y) - 1.4 - z))
    d = cut(0.6, d, both(0.5, box2(x, y - KEYPAD_Y, 42.0, 37.6, 0.6), deck_z(y) - 9 - z))
    d = cut(0.5, d, both(0.5, box2(ax - HOOK_X, y - 80, 3.2, 20.6, 2.6), 42 - z))
    return d


def split(x, y, z):
    """Positive above the case seam. The rear wall and the recess belong to the upper shell."""
    rear = np.maximum(y - 109, np.minimum(42 - np.abs(x), y - 90))
    return np.maximum(z - SEAM_Z, np.minimum(rear, z - 10.9))


def upper_shell(x, y, z):
    return both(0.5, body(x, y, z), 0.3 - split(x, y, z))


def vent(u, count, start, pitch):
    i = np.clip(np.round((u - start) / pitch), 0, count - 1)
    return np.abs(u - start - i * pitch) - 1.25


def lower_shell(x, y, z):
    d = both(0.5, body(x, y, z), split(x, y, z) + 0.3)
    high = np.maximum(z - 38, BASE_Z + 1 - z)
    slots = both(0.4, vent(x, 9, 41.4, 4.6), np.maximum(high, y - front_y(x, z) - 7))
    d = cut(0.4, d, slots)
    inner = side_x(y, z) - 7 - x
    for start, count in ((56.5, 10), (-15.5, 10)):
        d = cut(0.4, d, both(0.4, vent(y, count, start, 3.8), np.maximum(high, inner)))
    d = cut(0.6, d, both(0.5, np.hypot(x - 88, y - 38) - 10.6, z - 24))
    for px, py in ((79, 107.5), (-78, 107.5), (91, -27), (-91, -27)):
        d = cut(0.4, d, both(0.4, np.hypot(x - px, y - py) - 3.6, z - 20))
    return d


def tray(x, y, z):
    """Cord tray tab below the rear wall."""
    return both(0.8, both(1.5, np.abs(x - 48) - 20.5, np.abs(y - 113) - 7.5), np.abs(z - 9.5) - 1.6)


def core(x, y, z):
    """Black mass behind the vents and seams."""
    return both(1, np.maximum(body(x, y, z) + 5.5, z - 41), 15 - z)


# Handset. X runs along the handset with the microphone at -X, Z = 0 at the seam ends.
def handset_seam(s):
    return 23 - 23 * (s / 111) ** 2


def grip_z(s):
    return 17 - 7 * (np.clip(np.abs(s), 0, 60) / 48) ** 2


def cup_z(s):
    return -9 - 0.27 * (np.abs(s) - 50)


EAR_X, MIC_X, PLUG_X = 77.0, -79.0, 38.5


def rings(cx, layout):
    for radius, count, turn in layout:
        for k in range(count):
            a = 2 * np.pi * (k + turn) / count
            yield cx + radius * np.cos(a), radius * np.sin(a)


EAR_HOLES = list(rings(EAR_X, ((0, 1, 0), (5.2, 7, 0))))
MIC_HOLES = list(rings(MIC_X, ((0, 1, 0), (6.2, 7, 0.2), (12.2, 14, 0.3), (18.2, 18, 0.1))))


def handset(x, y, z):
    s, aw = np.abs(x), np.abs(y)
    seam = handset_seam(x)
    above = np.maximum(z - seam, 0)
    below = np.maximum(seam - z, 0)
    half = 23.6 + 4.6 * step(s, 14, 82)
    plan = both(21, aw - half + 0.2 * above + 0.1 * below,
                s - 114 + y * y / 120 + 0.25 * above + 0.08 * below)
    back = (z - (35.6 - 21 * (x / 108.5) ** 2 - 0.005 * y * y)) * (1 - 0.08 * step(s, 40, 110))
    shell = both(4, plan, back)
    face = cup_z(x)
    a, b = np.abs((x - EAR_X) / 25.5), np.abs(y / 23.5)
    face = face + (x > 0) * 6.0 * np.clip(1 - (a ** 2.6 + b ** 2.6), 0, 1) ** 0.8
    cup = both(3, (face - z) * 0.965, 49.5 + y * y / 60 - s)
    d = both(3.5, shell, join(9, (grip_z(x) - z) * 0.96, cup))
    d = cut(0.35, d, np.maximum(np.abs(z - seam) - 0.45, -(plan + 1.6)))
    for holes, r in ((EAR_HOLES, 1.35), (MIC_HOLES, 1.5)):
        gap = np.full_like(x, 1e3)
        for hx, hy in holes:
            gap = np.minimum(gap, np.hypot(x - hx, y - hy) - r)
        d = cut(0.3, d, np.maximum(gap, z - cup_z(x) - 12))
    plug = np.hypot(s - PLUG_X, y) - 3.7
    d = cut(0.3, d, np.maximum(plug, z - grip_z(x) - 1.6))
    tab = both(1.2, box2(y, z + 0.5, 6.2, 3.6, 1.5), np.abs(x + 112) - 5.4)
    return np.minimum(d, tab)


# Keypad parts lie flat here. The build script tilts them to the deck.
def bezel(x, y, z):
    px, py = KEY_PITCH
    u = np.abs((x / px + 2) % 1 - 0.5) * px
    v = np.abs((y / py + 2) % 1 - 0.5) * py
    a, b = (u - 8.0) / 2.4, (v - 6.9) / 2.5
    ridge = np.maximum(a, b) + np.maximum(0.3 - np.abs(a - b), 0) ** 2 / 1.2
    t = np.clip(ridge, 0, 1)
    top = 2.0 * (1 - t) + 0.9 * np.clip(t - 0.8, 0, 0.2) - 0.9 * np.clip(0.12 - t, 0, 0.12)
    d = both(0.4, box2(x, y, 41.6, 37.6, 0.5), (z - top) * 0.75)
    d = both(0.3, d, -7 - z)
    return cut(0.35, d, np.maximum(box2(u, v, 7.8, 6.7, 2.3), -6 - z))


def key_top(x, y):
    return 4.5 - 0.32 * np.clip(1 - np.maximum(np.abs(x) / 7.4, np.abs(y) / 6.3), 0, 1)


def key(x, y, z):
    lean = 0.035 * (z + 4)
    return both(0.75, box2(x, y, 7.6 - lean, 6.5 - lean, 2.1), (z - key_top(x, y)) * 0.99)


def key_solid(x, y, z):
    return np.maximum(key(x, y, z), -5 - z)


def hook(x, y, z):
    """Hook blade with a ridge along the top. Z = 0 is the contact line."""
    side = np.abs(x) - 2.5
    ends = np.abs(y) - 19.6 + 0.12 * np.maximum(z + 12, 0)
    d = both(1.8, side, ends)
    d = both(0.6, d, (np.abs(x) * 0.75 + z - 0.2 + 0.004 * y * y) * 0.8)
    return np.maximum(d, -18 - z)


def foot(x, y, z):
    r = np.hypot(x, y)
    d = both(1.2, both(0.8, r - 10.3 - 0.07 * z, -z), z - 11)
    a = (np.arctan2(y, x) / (2 * np.pi) * 3) % 1 - 0.5
    spoke = np.abs(a) * 2 * np.pi / 3 * r - 1.0
    bowl = both(0.5, np.maximum(np.maximum(r - 7.6, 2.6 - r), -spoke), z - 2)
    return cut(0.4, cut(0.4, d, bowl), np.maximum(r - 0.8, z - 3))


PARTS = {  # function, lower corner, upper corner, grid step
    "upper": (upper_shell, (-105, -53, 5), (105, 120, 79), 0.5),
    "lower": (lower_shell, (-105, -53, 1), (105, 120, 43), 0.45),
    "tray": (tray, (25, 103, 6), (71, 122, 13), 0.4),
    "core": (core, (-99, -46, 8), (99, 114, 44), 1.5),
    "handset": (handset, (-118, -30, -28), (116, 31, 38), 0.36),
    "bezel": (bezel, (-43, -39, -8.5), (43, 39, 4), 0.22),
    "key": (key_solid, (-9, -8, -6), (9, 8, 6), 0.14),
    "hook": (hook, (-4, -21, -19), (4, 21, 2), 0.2),
    "foot": (foot, (-13, -13, -1), (13, 13, 12), 0.25),
}


def gradient(name, v):
    f, _, _, h = PARTS[name]
    e = h * 0.2 * np.eye(3)
    return np.stack([f(*(v + e[i]).T) - f(*(v - e[i]).T) for i in range(3)], 1) / (0.4 * h)


def normals(name, v):
    """Take the shading from the exact shape, so a coarse mesh still looks smooth."""
    n = gradient(name, v)
    return (n / np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]).astype(np.float32)


def polygonize(name):
    """Sample only the blocks near the surface. Snap the vertices to the true surface."""
    f, lo, hi, h = PARTS[name]
    # The odd shift keeps the grid off the flat faces. A grid point on a face gives empty triangles.
    lo, hi = np.array(lo, float) - h * 0.3719, np.array(hi, float)
    block = 12
    n = np.ceil((hi - lo) / h / block).astype(int)
    grid = [lo[i] + h * np.arange(n[i] * block) for i in range(3)]
    mid = np.meshgrid(*[lo[i] + h * (block * np.arange(n[i]) + (block - 1) / 2) for i in range(3)], indexing="ij")
    rough = f(*mid)
    size = n * block
    field = np.repeat(np.repeat(np.repeat(rough, block, 0), block, 1), block, 2).astype(np.float32)
    near = np.argwhere(np.abs(rough) < h * block * 1.5)
    off = np.arange(block)
    for part in np.array_split(near, max(1, len(near) // 400)):
        ix = [part[:, i, None] * block + off for i in range(3)]
        p = [grid[i][ix[i]] for i in range(3)]
        shape = (len(part), block, block, block)
        x = np.broadcast_to(p[0][:, :, None, None], shape)
        y = np.broadcast_to(p[1][:, None, :, None], shape)
        z = np.broadcast_to(p[2][:, None, None, :], shape)
        field[ix[0][:, :, None, None], ix[1][:, None, :, None], ix[2][:, None, None, :]] = f(x, y, z)
    assert field.shape == tuple(size)
    verts, faces, _, _ = marching_cubes(field, 0, spacing=(h, h, h), gradient_direction="descent")
    v = verts.astype(float) + lo
    for _ in range(2):
        d, g = f(*v.T), gradient(name, v)
        move = g * (d / np.maximum((g * g).sum(1), 0.25))[:, None]
        v -= np.clip(move, -h * 0.3, h * 0.3)
    return v.astype(np.float32), faces.astype(np.int32), normals(name, v)
