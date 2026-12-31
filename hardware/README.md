# RedPhone hardware

The station connects an original desk phone to a Mac. The phone itself is not modified.

![Exploded view of the station](cad/renders/exploded.jpg)

| Page | Content |
| --- | --- |
| [Circuit](station/build.md) | Wiring scheme, pins, line feed, ring and audio |
| [Assembly](station/assembly.md) | Solder board, module wires and checks |
| [Enclosure](cad/README.md) | CAD model, print settings and case assembly |
| [Firmware](firmware/README.md) | Build, flash and use of the ESP32 code |

## Safety

- **Never connect the station to a public telephone line.** It is not isolated or certified for this use.
- The line carries up to 30 V. Disconnect USB before you change a wire. Wait until the 30 V output is below 1 V.
- A wiring error can put 30 V on the USB port. Use a USB charger, not the Mac, for the first power-on.
- Obey the polarity of the electrolytic capacitors. A reversed capacitor can burst at 30 V.

## Build order

1. [Select a phone](#select-a-phone) and buy the [parts](#parts).
2. Read the [circuit](station/build.md). Build it on a [breadboard](station/assembly.md#optional-breadboard) first if you use a different phone.
3. [Flash the firmware](firmware/README.md#build-and-flash) on the bare ESP32 board.
4. Solder the board and do the [checks in stages](station/assembly.md#checks).
5. [Print and assemble the case](cad/README.md).
6. Start the Bridge with [`--station`](../software/README.md#phone-station).

## Select a phone

The device uses a VEF-Tranzistors TAp-01LX. It has the same dialer chip and speech chip as the Siemens Tel 01.

![Open VEF TAp-01LX](station/photos/phone-inside.jpg)

Other phones are not tested. A suitable phone has these properties:

- **Tone dialing (DTMF).** The firmware does not decode pulse dialing, so a rotary phone cannot dial.
- **A two-wire analog line.** The phone gets its power from this line.
- **An electronic ringer.** The VEF rings at 30 V and 35 Hz. A mechanical bell usually needs a higher voltage and a lower frequency.

The printed socket fits the Soviet VT-4 plug of the VEF ([GOST 8810-81](https://meganorm.ru/Data1/7/7447/index.htm)).
For a different plug, change the socket in the CAD model or use an adapter.

## Parts

### Modules

| Part | Quantity | Notes |
| --- | ---: | --- |
| ESP32 DevKit V1, ESP-WROOM-32, 30 pins, CP2102, USB-C | 1 | Use a classic ESP32. The S3, C3 and C6 have no DAC. The case fits a board of 51 × 29 mm. |
| XL6009 step-up module | 1 | Adjustable output. The case fits a board of 49 × 23 mm. |
| L298N motor driver module | 1 | 44 × 44 mm |
| LCD1602 display with an I2C backpack | 1 | 5 V, address 0x27 or 0x3F, 80 × 36 mm |
| Push button, 12 × 12 mm, with a square post | 1 | The post is 4 × 4 mm. |
| Rocker switch KCD11, 2 pins | 1 | For the 5 V rail |
| Perforated board, 70 × 90 mm, single-sided | 1 | 24 × 30 holes at 2.54 mm |

### Components

| Part | Quantity | Name in the drawings |
| --- | ---: | --- |
| LM2904P or LM358, DIP-8, with a socket | 1 | U1 |
| LTV-814 or PC814 optocoupler, AC input, DIP-4 | 1 | U2 |
| P6KE39CA TVS diode, bidirectional | 1 | TVS |
| 1N4148 | 4 | D1–D4 |
| 390 Ω, 1 W | 2 | RA, RB |
| 100 Ω | 1 | RS |
| 1 kΩ | 5 | R6–R9, R15 |
| 10 kΩ | 10 | R1–R5, R10, R12, R13, R16, R17 |
| 20 kΩ | 1 | R14 |
| 100 kΩ | 1 | R11 |
| 100 µF, 50 V, electrolytic | 1 | C1 |
| 100 nF, 50 V, ceramic | 2 | C2, C4 |
| 470 µF, 16 V, electrolytic | 1 | C3 |
| 10 µF, electrolytic | 1 | C5 |
| 1 µF, 50 V, X7R | 2 | C6, C7 |

All resistors without a power rating are ¼ W. You can use a TVS diode with a standoff voltage of at least 31 V and a breakdown voltage of at most 45 V.

### Other material

- Two insulated 6.3 mm female flat connectors for the VT-4 plug
- Jumper wires, bare solid wire and insulated solid wire
- Four M4 × 20 and six M3 × 10 countersunk screws with nuts
- PETG filament in the colors that you like, about 290 g
- A multimeter, a soldering iron and flux

The modules and components cost about 150 PLN before delivery in Poland in December 2026. This price excludes the phone, the display, the button, the switch and the filament.
