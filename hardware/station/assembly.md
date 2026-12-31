# Assemble the station

This page describes the solder board, the module wires and the checks. The [wiring scheme](build.md#wiring-scheme) is the reference for the circuit.
Obey the [safety rules](../README.md#safety).

## Optional breadboard

A breadboard is useful if you use a different phone or different modules. This circuit is the same as the solder board.

![Complete circuit on a breadboard](drawings/breadboard.svg)

## Prepare the modules

1. Remove the jumpers 5V_EN, ENA and ENB from the L298N module.
2. Connect 5 V to the input of the XL6009. Connect a 10 kΩ resistor across its output.
3. Turn the trimmer until the output is 30 V. The voltage can stay the same for several turns.
4. Disconnect and connect the power three times. If the output exceeds 35 V, do not use the module.
5. Measure the resistance from VCC to SDA and from VCC to SCL on the display. If the value is not about 4.7 kΩ, see [the display](build.md#display).

## Solder the board

| Component side | Copper side, mirrored |
| --- | --- |
| ![Component side](drawings/board-components.svg) | ![Copper side](drawings/board-copper.svg) |

Row 30 is at the rear and row 1 is at the front. Column A is on the left, seen from the component side.
Each hole has its own copper pad. A trace is a bare wire that you solder along the pads.

1. Solder the eight dashed insulated wires on the component side.
2. For the ground link JG, solder only the end at V11. Keep V25 open.
3. Solder the parts from low to high. Raise RA and RB above the board, because they get warm.
4. Solder the socket for U1. Do not install U1 or C4 now.
5. Solder the module wires with the numbers from the drawing. Do not connect the modules.
6. Compare each part with the drawing. Then solder the straight traces on the copper side.
7. Check that V25 and V11 have no continuity. Then solder JG to V25.
8. Install C4 on the copper side between U1 pin 8 (N16) and pin 4 (K13). Insulate its leads.

These points need attention:

- The insulated wire C7–C25 must be at most 1.5 mm thick, because it runs between RA and TVS.
- Move the body of RA at least 2 mm toward B18, away from C7.
- Solder the wires for VIN and GND directly to the DevKit. They carry the full current, and a loose contact stops the station.
- You can solder one end of a jumper wire to the board and put its socket on the pins of a module.
- D10 (LA) and E9 (X) are diagonal neighbors. Check that they have no contact.

Three signals do not use the solder board:

| From | To |
| --- | --- |
| DevKit GPIO 26 | L298N IN1 |
| DevKit GPIO 33 | L298N IN2 |
| DevKit GPIO 23 | Push button, first leg |

The power switch connects DevKit VIN to P27.

### Change the layout

[`solder_board.py`](solder_board.py) contains each hole, trace and wire. It finds shorts, open nets and holes with two leads.

```sh
python3 solder_board.py
python3 solder_board.py drawings/board-components.svg top
python3 solder_board.py drawings/board-copper.svg bottom
```

## Checks

Do the checks in this order. If a value is wrong, stop and find the cause.

### 1. Without power

Keep all module wires disconnected. Remove U1 from its socket.
Run `python3 solder_board.py` to list the points of each net. Check the continuity between all points of one net.

| Points | Expected |
| --- | --- |
| D18–B18, D10–E9, E9–E7, L27–L25, H3–H5, N23–N22 | No continuity |
| K15–K14, K14–K13, N16–N15, N15–N14, N14–N13, I18–I16, A3–A27 | No continuity |
| B18 to B10, D30 to D23 | About 390 Ω each |
| K23 to K22 | About 100 Ω |
| A3 to X25 | Rises to about 10 kΩ |
| P27 to X25 | Rises and does not stay near 0 Ω |
| T18 to X25 | About 20 kΩ |
| K16 to X25 | About 500 Ω |
| H29, W21 and S29 to X25 | About 10 kΩ each |
| P19 to P15 | About 20 kΩ |
| C10 to F18, C10 to X25, F18 to X25 | Not near 0 Ω |

### 2. Supplies

![Wires for the supply check](drawings/check-power.svg)

Put the black probe on X19 for all voltage checks on this page. Insulate each free wire end.

1. Leave U1 out of its socket. Connect the wires in the drawing, but keep the XL6009 disconnected.
2. Connect the USB charger. Do the 5 V checks.
3. Disconnect USB. Install U1. The dot marks pin 1.
4. Connect the XL6009. Connect USB and do the 30 V checks.
5. If D3 is above 31 V, disconnect USB and adjust the XL6009.

| Red probe | 5 V checks | 30 V checks |
| --- | --- | --- |
| F27 and N16, 5 V | 4.5–5.2 V | 4.5–5.2 V |
| S18, 3.3 V | About 3.3 V | About 3.3 V |
| X13, VBIAS | About 1.65 V | About 1.65 V |
| D3, 30 V | 0 V | 29–31 V |

### 3. Line feed

![Wires for the line feed check](drawings/check-bridge.svg)

The [station firmware](../firmware/README.md) must be on the ESP32. It turns the line feed on after each start.

1. Disconnect USB. Wait until D3 is below 1 V.
2. Connect the wires in the drawing. Also connect GPIO 26 to IN1 and GPIO 33 to IN2.
3. Check that the 30 V rail, the 5 V rail and GND have no short circuit between them.
4. Connect the USB charger and do the checks.

| Red probe | Expected |
| --- | --- |
| D3, 30 V | 29–31 V |
| H29, ENA | About 3.3 V |
| D10, LA | About 28–30 V |
| D18, LB | Below 1.5 V |
| S23, HOOK | About 3.3 V |
| F20, T | 1.5–1.9 V |
| Q21, ADC | 1.5–1.8 V |

### 4. Display and button

![Wires for the display check](drawings/check-panel.svg)

1. Disconnect USB. Wait until D3 is below 1 V.
2. Connect VCC, GND, SDA and SCL of the display. Keep the wires to GPIO 21 and GPIO 22 insulated.
3. Connect the button between P25 and GPIO 23.
4. Connect USB. Check that W21 (SDA) and S29 (SCL) are at 3.0–3.5 V.
5. If the values are correct, disconnect USB. Then connect V21 to GPIO 21 and U29 to GPIO 22.
6. Connect USB. The display shows text, and a short press shows the next screen.

### 5. Phone

![All wires of the board](drawings/check-phone.svg)

1. [Find the line pair](#connect-the-phone) of your phone.
2. Disconnect USB. Connect the pair to C10 (LA) and F18 (LB). Put the handset down.
3. Connect the board to the Mac. Stop the Bridge.
4. Run `uv run --locked python tools/line_state.py feed` from `software/`.
5. Do the checks in the table.
6. Lift and replace the handset ten times. The script must report each change and no restart.
7. Lift the handset and press all keys. The display must show each key.
8. Put the handset down. Run the script again with `ring`. The phone must ring for 1 s with pauses of 3 s.
9. Lift the handset during a ring and during a pause. The ring must stop each time.

| Red probe | Black probe | Handset down | Handset up |
| --- | --- | --- | --- |
| D10, LA | D18, LB | 27–30 V | About 9 V with the VEF |
| F27, 5 V | X19 | 4.5–5.2 V | At least 4.5 V |
| S23, HOOK | X19 | About 3.3 V | Below 0.5 V |

Then start the Bridge with [`--station`](../../software/README.md#phone-station) and make a call.

## Connect the phone

The polarity of the line pair is not important. The station accepts both directions.

### VEF TAp-01LX

| Line connector in the phone | Line plug |
| --- | --- |
| ![Connectors AS and HS in the phone](photos/line-connector.jpg) | ![VT-4 plug](photos/plug.jpg) |

Hold the plug with the pins toward you and the plastic key at the bottom.
The top left pin is LA (AS-1, white). The bottom left pin is LB (AS-2, brown). The station does not use the two right pins.
Check this with a continuity test from the AS connector to the plug, because cords can be different.

Crimp a wire to each flat connector. Push the connectors onto the two pins, or put them into the [printed socket](../cad/README.md#vt-4-socket).

### A different phone

1. Find the two line wires of the phone. Check that they have no short circuit with the handset down and up.
2. Set the XL6009 to 12 V. Connect the phone in series with 390 Ω and 22 Ω between 12 V and ground.
3. Measure the voltage across the 22 Ω resistor. It must be near 0 V with the handset down.
4. Lift the handset. The voltage must increase. The VEF takes about 12 mA in this test, which gives about 0.27 V.
5. Measure the voltage across the phone with the handset up.
6. Calculate the current at 30 V: (27 V − phone voltage) ÷ 0.78 kΩ, in milliamps. The design needs 18–30 mA.
7. Set the XL6009 to 30 V again before you connect the L298N.
