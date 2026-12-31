"""Check and draw the layout of the 70 x 90 mm solder board.

Usage: python3 solder_board.py                          check the layout and print the connections
       python3 solder_board.py OUTPUT.svg top           draw the component side
       python3 solder_board.py OUTPUT.svg bottom        draw the copper side, mirrored, as you see it when you solder
       python3 solder_board.py OUTPUT.svg top STAGE     draw the module wires of one stage: power, bridge, panel or phone

The Mermaid scheme in build.md is the reference for the circuit.
Columns are A-X from left to right. Row 30 is at the rear and row 1 is at the front, seen from the component side.
Each trace is one straight run along a row. Insulated wires on the component side join the runs of one net.
"""

import sys

PARTS = {  # name: (value, {pin: (hole, net)})
    "RA": ("390 1W", {"1": ("B18", "OUT1"), "2": ("B10", "LA")}),
    "RB": ("390 1W", {"1": ("D30", "OUT2"), "2": ("D23", "SENSE")}),
    "RS": ("100", {"1": ("I23", "SENSE"), "2": ("I18", "LB")}),
    "TVS": ("P6KE39CA", {"1": ("D10", "LA"), "2": ("D18", "LB")}),
    "U2": ("LTV-814", {"1": ("K23", "SENSE"), "2": ("K22", "LB"), "3": ("N22", "GND"), "4": ("N23", "HOOK")}),
    "R1": ("10k", {"1": ("S23", "HOOK"), "2": ("S18", "3V3")}),
    "R2": ("10k", {"1": ("H29", "ENA"), "2": ("H25", "GND")}),
    "R3": ("10k", {"1": ("D3", "30V"), "2": ("D7", "GND")}),
    "C1": ("100u 50V", {"+": ("H3", "30V"), "-": ("H5", "GND")}),
    "C2": ("100n", {"1": ("B3", "30V"), "2": ("B5", "GND")}),
    "C3": ("470u 16V", {"+": ("L27", "5V"), "-": ("L25", "GND")}),
    "U1": ("LM2904P", {"1": ("K16", "TXO"), "2": ("K15", "TXO"), "3": ("K14", "DAC"), "4": ("K13", "AGND"), "5": ("N13", "RXP"), "6": ("N14", "RXN"), "7": ("N15", "RXO"), "8": ("N16", "5V")}),
    "R4": ("10k", {"1": ("U18", "3V3"), "2": ("U13", "VBIAS")}),
    "R5": ("10k", {"1": ("X13", "VBIAS"), "2": ("X19", "AGND")}),
    "C5": ("10u", {"+": ("Q13", "VBIAS"), "-": ("Q11", "AGND")}),
    "R6": ("1k", {"1": ("G16", "TXO"), "2": ("G20", "T")}),
    "R7": ("1k", {"1": ("E16", "TXO"), "2": ("E20", "T")}),
    "R8": ("1k", {"1": ("F16", "TXO"), "2": ("F11", "AGND")}),
    "R9": ("1k", {"1": ("I16", "TXO"), "2": ("I11", "AGND")}),
    "C6": ("1u", {"1": ("K20", "T"), "2": ("K18", "LB")}),
    "C7": ("1u", {"1": ("A10", "LA"), "2": ("A13", "RXC")}),
    "R10": ("10k", {"1": ("E13", "RXC"), "2": ("E9", "X")}),
    "R11": ("100k", {"1": ("T9", "X"), "2": ("T13", "VBIAS")}),
    "R12": ("10k", {"1": ("O9", "X"), "2": ("O13", "RXP")}),
    "R13": ("10k", {"1": ("R19", "RXN"), "2": ("R13", "VBIAS")}),
    "R14": ("20k", {"1": ("P19", "RXN"), "2": ("P15", "RXO")}),
    "R15": ("1k", {"1": ("Q15", "RXO"), "2": ("Q21", "ADC")}),
    "D1": ("1N4148", {"A": ("F20", "T"), "K": ("F27", "5V")}),
    "D2": ("1N4148", {"A": ("H13", "AGND"), "K": ("H20", "T")}),
    "D3": ("1N4148", {"A": ("S9", "X"), "K": ("S16", "5V")}),
    "D4": ("1N4148", {"A": ("J13", "AGND"), "K": ("J9", "X")}),
    "R16": ("10k", {"1": ("W21", "SDA"), "2": ("W25", "GND")}),
    "R17": ("10k", {"1": ("S29", "SCL"), "2": ("S25", "GND")}),
    "JG": ("insulated wire", {"1": ("V25", "GND"), "2": ("V11", "AGND")}),
}

COPPER_PARTS = {  # This position keeps C4 near U1. Insulate its leads.
    "C4": ("100n", {"1": ("N16", "5V"), "2": ("K13", "AGND")}),
}

WIRES = {  # wire to another module: (hole, net)
    "L298 +12V": ("E3", "30V"),
    "L298 GND": ("F5", "GND"),
    "L298 +5V": ("B27", "5V"),
    "L298 OUT1": ("A18", "OUT1"),
    "L298 OUT2": ("C30", "OUT2"),
    "L298 ENA": ("F29", "ENA"),
    "XL IN+": ("A27", "5V"),
    "XL IN-": ("E25", "GND"),
    "XL OUT+": ("A3", "30V"),
    "XL OUT-": ("C5", "GND"),
    "SWITCH 5V": ("P27", "5V"),
    "ESP GND": ("X25", "GND"),
    "ESP D27": ("G29", "ENA"),
    "ESP D34": ("T23", "HOOK"),
    "ESP 3V3": ("T18", "3V3"),
    "ESP D25": ("J14", "DAC"),
    "ESP VP": ("T21", "ADC"),
    "ESP D21": ("V21", "SDA"),
    "ESP D22": ("U29", "SCL"),
    "LCD SDA": ("X21", "SDA"),
    "LCD SCL": ("T29", "SCL"),
    "LCD VCC": ("R27", "5V"),
    "LCD GND": ("Q25", "GND"),
    "BUTTON GND": ("P25", "GND"),
    "VEF LA": ("C10", "LA"),
    "VEF LB": ("F18", "LB"),
    "KNOB +": ("V18", "3V3"),
    "KNOB GND": ("U25", "GND"),
}

TRACES = {  # net: straight runs on the copper side
    "30V": "A3-H3",
    "3V3": "S18-V18",
    "5V": "A27-T27 N16-T16",
    "ADC": "Q21-T21",
    "AGND": "W19-X19 G13-K13 F11-W11",
    "DAC": "J14-K14",
    "ENA": "F29-H29",
    "GND": "C25-X25 N22-O22 C7-E7 B5-H5",
    "HOOK": "N23-T23",
    "LA": "A10-D10",
    "LB": "J22-K22 D18-K18",
    "OUT1": "A18-B18",
    "OUT2": "C30-D30",
    "RXC": "A13-E13",
    "RXN": "O19-R19 N14-O14",
    "RXO": "N15-Q15",
    "RXP": "N13-O13",
    "SCL": "S29-U29",
    "SDA": "V21-X21",
    "SENSE": "D23-K23",
    "T": "E20-K20",
    "TXO": "E16-K16 K16-K15",
    "VBIAS": "Q13-X13",
    "X": "E9-T9",
}

JUMPERS = [  # insulated wires on the component side: (net, hole, hole)
    ("GND", "O22", "O25"),
    ("GND", "C7", "C25"),
    ("GND", "E7", "E5"),
    ("5V", "T16", "T27"),
    ("AGND", "G11", "G13"),
    ("AGND", "W19", "W11"),
    ("LB", "J22", "J18"),
    ("RXN", "O14", "O19"),
]

HOT = {"30V", "OUT1", "OUT2"}  # Keep one empty hole between these nets and all other nets.
POWER_WIRES = "SWITCH 5V,ESP GND,ESP 3V3,XL IN+,XL IN-,XL OUT+,XL OUT-"
BRIDGE_WIRES = POWER_WIRES + ",L298 +12V,L298 GND,L298 +5V,L298 OUT1,L298 OUT2,L298 ENA,ESP D27,ESP D34,ESP D25,ESP VP"
PANEL_WIRES = BRIDGE_WIRES + ",LCD VCC,LCD GND,LCD SDA,LCD SCL,ESP D21,ESP D22,BUTTON GND"
STAGES = {  # check of the complete board: the wires to other modules that are connected
    "power": POWER_WIRES,
    "bridge": BRIDGE_WIRES,
    "panel": PANEL_WIRES,
    "phone": PANEL_WIRES + ",VEF LA,VEF LB",
}
COLORS = {
    "30V": "#e67e00", "OUT1": "#7b2cbf", "OUT2": "#00838f", "5V": "#d62828", "3V3": "#c79a00", "GND": "#222222",
    "AGND": "#6b7280", "LA": "#d0006f", "LB": "#0057d9", "SENSE": "#8d6e63", "HOOK": "#7b5200", "ENA": "#d6006c",
}


def xy(hole):
    return ord(hole[0]) - 64, int(hole[1:])


def run(text):
    """Return all holes of one straight run."""
    (a, b), (c, d) = map(xy, text.split("-"))
    if a != c and b != d:
        raise ValueError(f"Not straight: {text}")
    steps = max(abs(c - a), abs(d - b))
    return [(a + (c - a) * i // steps, b + (d - b) * i // steps) for i in range(steps + 1)]


def pins():
    """Yield the label, the hole and the net of each part lead and each wire to a module."""
    for name, (_, leads) in PARTS.items():
        for pin, (hole, net) in leads.items():
            yield f"{name}.{pin}", hole, net
    for name, (hole, net) in WIRES.items():
        yield name, hole, net


def check():
    problems, owner, parent, leads = [], {}, {}, {}

    def root(cell):
        while parent[cell] != cell:
            cell = parent[cell]
        return cell

    def claim(cell, net, label):
        parent.setdefault(cell, cell)
        if owner.setdefault(cell, net) != net:
            problems.append(f"Short at {chr(64 + cell[0])}{cell[1]}: {owner[cell]} and {net} ({label})")

    for label, hole, net in pins():
        claim(xy(hole), net, label)
        if leads.setdefault(hole, label) != label:
            problems.append(f"Two leads in {hole}: {leads[hole]} and {label}")
    for net, runs in TRACES.items():
        for text in runs.split():
            cells = run(text)
            for cell in cells:
                claim(cell, net, text)
            for a, b in zip(cells, cells[1:]):
                parent[root(a)] = root(b)
    for net, a, b in JUMPERS:
        for hole in (a, b):
            claim(xy(hole), net, "jumper")
            if leads.setdefault(hole, "jumper") != "jumper" or sum(hole in j[1:] for j in JUMPERS) > 1:
                problems.append(f"Two leads in {hole}")
        parent[root(xy(a))] = root(xy(b))
    nets = {}
    for label, hole, net in pins():
        nets.setdefault(net, []).append((label, hole))
    for name, (_, ends) in COPPER_PARTS.items():
        for pin, (hole, net) in ends.items():
            if hole not in leads:
                problems.append(f"No lead under {name}.{pin} at {hole}")
            claim(xy(hole), net, name)
            nets.setdefault(net, []).append((f"{name}.{pin}", hole))
    for net, points in nets.items():
        if len({root(xy(hole)) for _, hole in points}) > 1:
            problems.append(f"Open net: {net}")
    for (x, y), net in owner.items():
        if not (1 <= x <= 24 and 1 <= y <= 30) or (x in (1, 2, 23, 24) and y in (1, 2, 29, 30)) or (x > 22 and y < 6):
            problems.append(f"Keep clear: {chr(64 + x)}{y}")
        for near in ((x + 1, y), (x, y + 1)):
            other = owner.get(near, net)
            if other != net and HOT & {net, other}:
                problems.append(f"No empty hole between {net} and {other} at {chr(64 + x)}{y}")
    return nets, problems


def draw(path, bottom, stage=None):
    parts, traces, jumpers, copper = PARTS, TRACES, JUMPERS, COPPER_PARTS
    wires = {name: WIRES[name] for name in STAGES[stage].split(",")} if stage else WIRES
    pitch, left, top = 38, 170, 165
    out = []

    def at(cell):
        x = 25 - cell[0] if bottom else cell[0]
        return left + (x - 1) * pitch, top + (30 - cell[1]) * pitch

    def text(x, y, value, size=13, color="#222", anchor="middle", weight=400):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
                   f'font-weight="{weight}">{value}</text>')

    def line(a, b, color, width, extra=""):
        out.append(f'<line x1="{a[0]}" y1="{a[1]}" x2="{b[0]}" y2="{b[1]}" stroke="{color}" stroke-width="{width}" '
                   f'stroke-linecap="round" {extra}/>')

    width, height = 2 * left + 23 * pitch, 2 * top + 29 * pitch
    legend = any(xy(hole)[0] not in (1, 24) and xy(hole)[1] not in (1, 30) for hole, _ in wires.values())
    board_width, width = width, width + (190 if legend else 0)  # Wires inside the board get numbers and a list.
    out.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
               f'height="{height}" font-family="Helvetica, Arial, sans-serif">')
    out.append(f'<rect width="{width}" height="{height}" fill="#fff"/>')
    out.append(f'<rect x="{left - 58}" y="{top - 52}" width="{23 * pitch + 116}" height="{29 * pitch + 104}" rx="10" '
               f'fill="{"#e9d3b0" if bottom else "#f3e6d0"}" stroke="#a9824f"/>')
    side = "COPPER SIDE, mirrored" if bottom else "COMPONENT SIDE"
    text(width / 2, 24, f"{side}. Rear edge is at the top.{f' Stage {stage}.' if stage else ''}", 18, weight=700)
    for y in range(1, 31):
        _, py = at((1, y))
        for px in (left - 40, left + 23 * pitch + 40):
            text(px, py + 5, y, 13, "#7a5a2e")
        for x in range(1, 25):
            cx, cy = at((x, y))
            out.append(f'<circle cx="{cx}" cy="{cy}" r="{7 if bottom else 4}" fill="{"#d9a04f" if bottom else "#fff"}" stroke="#a9824f"/>')
    for net, runs in traces.items():
        for item in runs.split():
            cells = run(item)
            line(at(cells[0]), at(cells[-1]), COLORS.get(net, "#0a8f4d"), 11 if bottom else 7, "" if bottom else 'opacity=".22"')
    links = list(jumpers)
    if "JG" in parts and xy(parts["JG"][1]["1"][0])[0] == xy(parts["JG"][1]["2"][0])[0]:  # Draw a long JG as a wire.
        ends = parts["JG"][1]
        links.append(("GND", ends["1"][0], ends["2"][0]))
        parts = {name: part for name, part in parts.items() if name != "JG"}
    if not bottom:
        for name, (value, leads) in parts.items():
            points = [at(xy(hole)) for hole, _ in leads.values()]
            x1, x2 = min(p[0] for p in points), max(p[0] for p in points)
            y1, y2 = min(p[1] for p in points), max(p[1] for p in points)
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            if name[0] == "U":
                out.append(f'<rect x="{x1 - 12}" y="{y1 - 12}" width="{x2 - x1 + 24}" height="{y2 - y1 + 24}" rx="5" fill="#333" opacity=".88"/>')
                text(mx, my + 1, name, 15, "#fff", weight=700)
                text(mx, my + 17, value, 11, "#fff")
                for pin, (hole, _) in leads.items():
                    px, py = at(xy(hole))
                    out.append(f'<circle cx="{px}" cy="{py}" r="9" fill="{"#ffd84d" if pin == "1" else "#ddd"}"/>')
                    text(px, py + 4, pin, 11, weight=700)
                continue
            line(points[0], points[1], "#888", 3)
            if name in ("C1", "C3", "C5"):
                radius = {"C1": 60, "C3": 75, "C5": 37}[name]
                out.append(f'<circle cx="{mx}" cy="{my}" r="{radius}" fill="#4a5a78" opacity=".45"/>')
                for (px, py), sign in zip(points, "+−"):
                    out.append(f'<circle cx="{px}" cy="{py}" r="9" fill="{"#d62828" if sign == "+" else "#222"}"/>')
                    text(px, py + 5, sign, 15, "#fff", weight=700)
                offset = 34 if y1 == y2 else 0
                text(mx + (0 if offset else 24), my - 8 + offset, name, 13, weight=700, anchor="middle" if offset else "start")
                text(mx + (0 if offset else 24), my + 7 + offset, value, 11, anchor="middle" if offset else "start")
                continue
            big = name in ("RA", "RB", "TVS")
            length = max(abs(x2 - x1), abs(y2 - y1)) - (44 if abs(x2 - x1) + abs(y2 - y1) > 90 else 28)
            thick = 34 if big else 26
            fill = {"D": "#f0a35a", "T": "#f0a35a", "C": "#ffe3b0", "J": "#ddd"}.get(name[0], "#bcd8ee")
            turn = "" if y1 == y2 else f'transform="rotate(-90 {mx} {my})"'
            out.append(f'<g {turn}><rect x="{mx - length / 2}" y="{my - thick / 2}" width="{length}" height="{thick}" rx="5" fill="{fill}" stroke="#345"/>')
            if name[0] == "D":  # The stripe marks the cathode.
                ahead = points[1][0] > points[0][0] if y1 == y2 else points[1][1] < points[0][1]
                out.append(f'<rect x="{mx + (length / 2 - 10 if ahead else 4 - length / 2)}" y="{my - thick / 2}" width="6" height="{thick}" fill="#111"/>')
            if length < 60:
                text(mx, my - 1, name, 11, weight=700)
                text(mx, my + 10, value if name != "JG" else "wire", 9)
            else:
                text(mx, my + 5, f"{name}  {value}" if name[0] != "D" else name, 12, weight=700)
            out.append("</g>")
            for point in points:
                out.append(f'<circle cx="{point[0]}" cy="{point[1]}" r="5" fill="#222"/>')
        for index, (net, a, b) in enumerate(links):
            (x1, y1), (x2, y2) = at(xy(a)), at(xy(b))
            color = COLORS.get(net, "#0a8f4d")
            bow = 26 if index % 2 else -26  # The bow separates two wires in one row.
            bend = (x1 - 44 * (index >= len(jumpers)), (y1 + y2) / 2) if x1 == x2 else ((x1 + x2) / 2, y1 + bow)
            for paint, size, dash in (("#fff", 9, ""), (color, 5, 'stroke-dasharray="12 7"')):
                out.append(f'<path d="M{x1} {y1} Q{bend[0]} {bend[1]} {x2} {y2}" fill="none" stroke="{paint}" stroke-width="{size}" {dash}/>')
            if index >= len(jumpers):
                out.append(f'<rect x="{x1 - 40}" y="{y1 + 60}" width="26" height="18" rx="3" fill="#fff" stroke="#222"/>')
                text(x1 - 27, y1 + 74, "JG", 12, weight=700)
            for px, py in ((x1, y1), (x2, y2)):
                out.append(f'<circle cx="{px}" cy="{py}" r="7" fill="{color}" stroke="#fff" stroke-width="2"/>')
    else:
        for label, hole, net in pins():
            if label in WIRES or (label.split(".")[0] not in parts and not label.startswith("JG")):
                continue
            px, py = at(xy(hole))
            out.append(f'<circle cx="{px}" cy="{py}" r="12" fill="#fff" stroke="{COLORS.get(net, "#0a8f4d")}" stroke-width="3"/>')
            text(px, py + 3, label, 8, weight=700)
        for net, a, b in jumpers:
            for hole in (a, b):
                px, py = at(xy(hole))
                out.append(f'<rect x="{px - 11}" y="{py - 9}" width="22" height="18" rx="3" fill="#111"/>')
                text(px, py + 4, "J", 11, "#fff", weight=700)
        for name, (value, ends) in copper.items():
            (x1, y1), (x2, y2) = (at(xy(hole)) for hole, _ in ends.values())
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            x1, y1, x2, y2 = (x1 + (mx - x1) * .25, y1 + (my - y1) * .25, x2 + (mx - x2) * .25, y2 + (my - y2) * .25)
            line((x1, y1), (x2, y2), "#fff", 9)
            line((x1, y1), (x2, y2), "#0891b2", 5)
            out.append(f'<rect x="{mx - 27}" y="{my - 15}" width="54" height="30" rx="5" fill="#ffe3b0" stroke="#345" stroke-width="2"/>')
            text(mx, my - 1, name, 12, weight=700)
            text(mx, my + 11, value, 11)
    for row, (name, (hole, net)) in enumerate(wires.items(), 1):
        number = list(WIRES).index(name) + 1  # A stage keeps the numbers of the complete drawing.
        cell = xy(hole)
        px, py = at(cell)
        color = COLORS.get(net, "#0a8f4d")
        out.append(f'<circle cx="{px}" cy="{py}" r="{13 if legend else 11}" fill="{color}" stroke="#fff" stroke-width="2"/>')
        if legend:
            text(px, py + 5, number, 13, "#fff", weight=700)
            ly = top + row * 30
            out.append(f'<circle cx="{board_width - 85}" cy="{ly}" r="13" fill="{color}"/>')
            text(board_width - 85, ly + 5, number, 13, "#fff", weight=700)
            text(board_width - 64, ly + 5, f"{name}, {hole}", 14, anchor="start", weight=700)
            continue
        if cell[0] in (1, 24):
            right = px > board_width / 2
            line((px, py), (px + (62 if right else -62), py), color, 3)
            text(px + (66 if right else -66), py + 5, name, 13, color, "start" if right else "end", 700)
        else:
            rear = cell[1] == 30
            ty = py - 58 if rear else py + 58
            line((px, py), (px, ty), color, 3)
            out.append(f'<g transform="rotate(-35 {px} {ty})">')
            text(px, ty - 4 if rear else ty + 14, name, 12, color, "start" if rear else "end", 700)
            out.append("</g>")
    for x in range(1, 25):
        px, _ = at((x, 1))
        for py in (top - 34, top + 29 * pitch + 44):
            out.append(f'<rect x="{px - 9}" y="{py - 13}" width="18" height="17" rx="3" fill="#f3e6d0"/>')
            text(px, py, chr(64 + x), 14, "#7a5a2e", weight=700)
    out.append("</svg>")
    with open(path, "w") as file:
        file.write("\n".join(out))


def main():
    nets, problems = check()
    if len(sys.argv) > 1:
        draw(sys.argv[1], sys.argv[2] == "bottom", *sys.argv[3:4])
    else:
        for net, points in nets.items():
            print(f"{net}: " + ", ".join(f"{label} {hole}" for label, hole in points))
    for problem in problems:
        print("PROBLEM:", problem)
    print(f"{len(PARTS) + len(COPPER_PARTS)} parts, {len(WIRES)} wires, {len(JUMPERS)} jumpers, {len(problems)} problems")
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()
