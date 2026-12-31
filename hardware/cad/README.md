# Station enclosure

The case has a hood, a base and a front panel (fascia). It measures 192 × 138 × 60 mm. [CadQuery](https://cadquery.readthedocs.io/) makes the parts from [`enclosure.py`](enclosure.py).

| Front | Rear |
| --- | --- |
| ![Front of the case](renders/front.jpg) | ![Rear of the case](renders/rear.jpg) |

## Make the files

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). Run these commands from `hardware/cad`.

```sh
uv run --locked enclosure.py
uv run --script overhangs.py out/enclosure/*.stl
```

The STL files and the STEP assembly go to `out/enclosure/`. All dimensions are in millimeters.
The first script stops if parts overlap. The second script lists areas that start in the air.
Only the hood can fail this check, at the lower edge of its front opening. The slicer supports this edge.

## Print

The printed case uses PETG at 245 °C, 0.20 mm layers, three walls and a textured PEI plate on a Bambu Lab P2S.
Print the small parts first. Fit the display, the button and the contacts before you print the base and the hood.

| Part | File | Count | Orientation |
| --- | --- | ---: | --- |
| Sliding keys | `keys.stl` | 15, with three spares in the file | On their side |
| Fascia | `fascia.stl` | 1 | Front on the bed |
| Fascia clamps | `clamps.stl` | 4 | Flat top on the bed |
| Button cap | `cap.stl` | 1 | Front on the bed |
| Button wedge | `bar.stl` | 1 | On its side |
| Contact seat and cover | `contact-seat.stl`, `contact-cover.stl` | 1 each | Outer face on the bed, grooves up |
| Base | `base.stl` | 1 | Upright |
| Hood | `hood.stl` | 1 | Top on the bed. Support the front opening. |

The complete case needs about 290 g of filament and about 11.5 hours.

## Check the boards

Modules from different sellers have different sizes. Compare them with the model before you print the base.

| Board | Size in the model |
| --- | --- |
| ESP32 DevKit, without the USB port | 51.0–51.9 × 29 |
| L298N | 44 × 44 |
| XL6009 | 49 × 23 |
| Solder board | 70 × 90 |
| LCD1602 | 80 × 36, with a bezel of 71 × 24 × 8 |
| Push button | 12 × 12, with a post of 4 × 4 |
| Rocker switch | 13 × 8 below the rim, 15 deep with its terminals |

## Assemble

![Modules in the base](renders/inside.jpg)

| Screw | Count | Location |
| --- | ---: | --- |
| M4 × 20, countersunk | 4 | Hood, from below |
| M3 × 10, countersunk | 6 | Four in the fascia and two in the contact cover |

1. Push each nut into its side slot.
2. Load each sliding key through its post. Retract the key, seat the board and push the key back.
3. Put the USB end of the ESP32 below the two ledges of the rear wall. One key holds the antenna end.
4. Put the button on its seats. Push the thin end of the wedge through both posts until it is tight.
5. Hold the display with four keys.
6. Install the two contacts in the [socket](#vt-4-socket).
7. Fit the rocker switch in the rear wall. Connect the wires and keep them clear of the vents.
8. Install the fascia with its clamps. Then install the hood.
9. Put feet of 2–3 mm below the base. Without them, the table closes the lower vents.

To release a board, pull the notch in the tail of its key. No part uses snap clips.

## VT-4 socket

The socket accepts the VT-4 plug of the VEF in one orientation only. Two insulated 6.3 mm female connectors make the contact.
[`vt4.py`](vt4.py) contains the plug geometry. Run `uv run --locked vt4.py` to make a small plate, `out/vt4-fit.stl`, that tests the fit.

1. Check the plate with the plug disconnected from the station.
2. Put both contacts into the seat. Close the cover with two screws.
3. Insert and remove the plug several times. The contacts must not move, turn or pull out.
4. Check that no metal is exposed when the plug is out. The line carries up to 30 V.
