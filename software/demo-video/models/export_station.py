"""Export the visible station parts in assembly coordinates using the CAD environment."""

import sys
from pathlib import Path

import cadquery as cq

video = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(video.parents[1] / "hardware" / "cad"))
from enclosure import parts

output = video / "build" / "models" / "station"
output.mkdir(parents=True, exist_ok=True)
for name in ("Base", "Hood", "Fascia", "Button_cap", "LCD_glass", "LCD_bezel"):
    shape, _ = parts[name]
    cq.exporters.export(shape, str(output / f"{name}.stl"), tolerance=0.025)
