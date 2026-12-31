# Station circuit

The station replaces a telephone exchange for one phone. It feeds the line, rings the phone, detects the handset and carries the sound.
See the [parts list](../README.md#parts) for the components and the [assembly page](assembly.md) for the solder board.

## Wiring scheme

These three diagrams are the reference for the circuit. Update them when the design changes.
All grounds connect together: DevKit, XL6009, L298N, LM358, the LTV-814 emitter and the display.

### Power and line

```mermaid
flowchart TB
    Mac["Mac or USB charger"] -->|"USB, 5 V"| ESP["ESP32 DevKit"]
    ESP -->|"VIN"| Switch["Power switch"]
    Switch -->|"5 V rail, 470 µF"| Boost["XL6009 boost module<br/>5 V → 30 V<br/>10 kΩ, 100 µF 50 V and 100 nF<br/>across the output"]
    Switch -->|"5 V rail → +5V"| HB["L298N module<br/>jumpers 5V_EN, ENA and ENB removed"]
    Boost -->|"30 V → +12V"| HB
    ESP -->|"GPIO 26 → IN1<br/>GPIO 33 → IN2<br/>GPIO 27 → ENA, 10 kΩ to GND"| HB
    HB ---|"OUT1"| RA["RA 390 Ω, 1 W"]
    HB ---|"OUT2"| RB["RB 390 Ω, 1 W"]
    RB --- Hook["LTV-814 AC optocoupler<br/>RS 100 Ω in parallel with its LEDs"]
    Hook -->|"collector → GPIO 34<br/>10 kΩ to 3.3 V"| ESP
    RA ---|"node LA"| Phone["Phone<br/>P6KE39CA across the line pair"]
    Hook ---|"node LB"| Phone
```

### Audio

```mermaid
flowchart LR
    DAC["GPIO 25<br/>DAC"] --> TX["U1A, half of LM358<br/>voltage follower"]
    TX -->|"500 Ω, node T"| CT["1 µF X7R"]
    CT --> LB["Line wire LB"]
    LA["Line wire LA"] --> CR["1 µF X7R"]
    CR -->|"10 kΩ, node X"| RX["U1B, half of LM358<br/>gain of 3"]
    RX -->|"1 kΩ"| ADC["GPIO 36<br/>ADC"]
```

U1 gets 5 V at pin 8, with 100 nF to ground. The [audio path](#audio-path) gives all resistors and diodes.

### Display, button and knob

```mermaid
flowchart LR
    Rail["5 V rail"] -->|"VCC"| LCD["LCD1602<br/>with I2C backpack"]
    ESP["ESP32 DevKit"] <-->|"GPIO 21, SDA<br/>10 kΩ to GND"| LCD
    ESP -->|"GPIO 22, SCL<br/>10 kΩ to GND"| LCD
    Button["Push button<br/>to GND"] -->|"GPIO 23"| ESP
    Knob["Volume knob, optional<br/>3.3 V only"] -.->|"CLK → GPIO 18<br/>DT → GPIO 19<br/>SW → GPIO 4"| ESP
```

## How the line works

The L298N bridge connects the two line wires to the 30 V rail and to ground. The ESP32 selects the polarity.

| State | ENA | IN1 | IN2 | Line |
| --- | --- | --- | --- | --- |
| Off | Low | — | — | No voltage |
| Idle and talk | High | High | Low | About 28 V DC with the handset down, about 24 mA with the handset up |
| Ring | High | Toggles at 35 Hz | Inverse of IN1 | Square wave of about ±28 V |

- **Feed.** RA and RB limit the loop current. At about 9 V across the phone, the current is about 23 mA. A short circuit gives about 36 mA and 0.5 W in each resistor.
- **Ring.** The ringer connects to the line through a capacitor. The capacitor blocks the DC feed. Only the polarity reversal rings the phone.
- **Handset.** With the handset up, current flows through the optocoupler and its shunt. With the handset down, the ringer capacitor blocks DC, so the LED stays off.
- **Protection.** The P6KE39CA clamps the line pair above about 37 V. The L298N module has clamp diodes on its outputs.

## GPIO map

| GPIO | Direction | Connection |
| --- | --- | --- |
| 26 | Output | L298N IN1 |
| 33 | Output | L298N IN2 |
| 27 | Output | L298N ENA. A 10 kΩ pull-down keeps the bridge off during a reset. |
| 34 | Input only | LTV-814 collector. 10 kΩ pull-up to 3.3 V. Low means current in the loop. |
| 25 | DAC 1 | U1A input, audio to the phone |
| 36 (VP) | ADC 1, channel 0 | U1B output through 1 kΩ, audio from the phone |
| 21 | Open drain, both directions | SDA of the display. 10 kΩ to GND. |
| 22 | Open drain | SCL of the display. 10 kΩ to GND. |
| 23 | Input, internal pull-up | Push button to GND. Low means pressed. |
| 18, 19, 4 | Inputs | CLK, DT and SW of the optional volume knob. The firmware does not use SW. |
| 1, 3 | UART 0 | USB serial chip to the Mac |

The map avoids the strapping pins 0, 2, 5, 12 and 15 and the flash pins 6–11.
ADC 1 stays usable with the radio on. ADC 2 does not.

## Power modules

- **XL6009.** Set its output to 30 V before you connect anything to it. A 10 kΩ resistor across the output gives a small load and discharges the capacitor after power off.
- **30 V filter.** Put 100 µF, 50 V and 100 nF, 50 V across the output. All capacitors on this side need a rating of at least 35 V.
- **L298N jumpers.** Remove 5V_EN, ENA and ENB. Above 12 V the regulator on the module must stay off.
- **L298N supply.** Connect the 5 V rail to the terminal +5V and the 30 V rail to the terminal +12V. The terminal name is only a label. The L298 accepts up to 46 V.
- **L298N inputs.** They accept 3.3 V logic. Leave ENB, IN3 and IN4 open.

## Hook detector

```text
OUT2 ── RB 390 Ω ──┬─ LTV-814 LEDs ─┬── LB ── line b
                   └── RS 100 Ω ────┘
LTV-814 collector ── GPIO 34, 10 kΩ to 3.3 V
LTV-814 emitter   ── GND
```

The LTV-814 has two LEDs in inverse parallel, so it works with both line polarities.
The shunt sets the threshold. With 100 Ω, the LED turns on above about 12 mA. You can use 100–150 Ω.

- **Pickup and hangup.** GPIO 34 low means that the handset is up. The firmware debounces it for 10 ms.
- **Pickup during a ring.** Each polarity edge charges the ringer capacitor for 2–5 ms. The firmware reads GPIO 34 only in the second half of each half-period.

## Audio path

```text
3.3 V ── 10 kΩ ──┬── 10 kΩ ── GND         VBIAS = 1.65 V, 10 µF to GND
                 VBIAS

TX: GPIO 25 ── U1A (+), U1A out → U1A (−)   voltage follower
    U1A out ── 500 Ω ── T ── 1 µF ── LB     two 1 kΩ in parallel
    U1A out ── 500 Ω ── GND                 pull-down, two 1 kΩ in parallel
    T ── 1N4148 to 5 V, 1N4148 from GND

RX: LA ── 1 µF ── 10 kΩ ── X ── 10 kΩ ── U1B (+)
    X ── 100 kΩ ── VBIAS
    X ── 1N4148 to 5 V, 1N4148 from GND
    U1B (−) ── 10 kΩ ── VBIAS,  U1B (−) ── 20 kΩ ── U1B out
    U1B out ── 1 kΩ ── GPIO 36
```

- **To the phone.** The DAC idles at mid-scale. U1A buffers it. The signal enters the line at LB.
- **From the phone.** Speech current makes a voltage across RA. U1B amplifies it by 3 around VBIAS. A higher gain clips the DTMF keys.
- **Pull-down.** The LM2904P output has no static bias. A [load resistor to ground](https://www.ti.com/lit/an/sloa277b/sloa277b.pdf#page=15) prevents a delay when the output current changes direction.
- **Clamps.** During a ring, each line wire changes by about 28 V to ground. The diodes send the edge current to the rails. The series resistors protect U1 and GPIO 36.
- **Levels.** The firmware limits the DAC signal to 0.9 V peak. The noise at GPIO 36 was 8–14 mV RMS on the breadboard, and a DTMF key gives about 600 mV RMS.

The classic ESP32 needs at least 20 kHz for its continuous ADC driver. The firmware reads the ADC at 32 kHz and writes the DAC at 16 kHz from a timer.

## Display, button and power switch

### Power switch

The switch is between the DevKit VIN pin and the 5 V rail. It turns off the XL6009, the L298N, the LM358 and the display.
The ESP32 stays on through USB. Turn the switch off before you flash the board.
The switch does not turn off the 3.3 V supply, so disconnect USB before you change a wire.

### Display

The display needs 5 V for its contrast. Its backpack has pull-up resistors from SDA and SCL to 5 V, but the ESP32 pins do not accept 5 V.
The two resistors to GND make a divider with these pull-ups.

| Pull-up on the backpack | Resistor to GND | SDA and SCL at 4.9 V | At 5.2 V |
| --- | --- | ---: | ---: |
| 4.7 kΩ | 10 kΩ | 3.3 V | 3.5 V |
| 10 kΩ | 20 kΩ | 3.3 V | 3.5 V |

Measure the pull-ups on the module without power and select the resistors from the table. For a different value, calculate the resistors again.
Connect the ESP32 only if both lines are at 3.0–3.5 V.

The divider gives slightly less than the level that the PCF8574 data sheet guarantees. If the display is not reliable, use an I2C level shifter with BSS138 transistors.
The blue trimmer sets the contrast. The backlight needs a jumper cap on the LED pins of the backpack.

### Volume knob

The knob is optional, and the case has no opening for it. The firmware supports it, but nobody tested it on the board.
Use a rotary encoder module such as the KY-040. It can only decrease the volume.

Connect + to 3.3 V, never to 5 V. Connect GND to GND, CLK to GPIO 18, DT to GPIO 19 and SW to GPIO 4.

## Ring

The phone rings at 35 Hz for 1 s, with pauses of 3 s. The ringer chip of the VEF accepts 23–54 Hz.
If another phone does not ring at 30 V, you can increase the XL6009 output. Keep it below 35 V because of the capacitor ratings.

## Power budget

USB supplies the complete station through the DevKit.

| State | Current without the ESP32 |
| --- | ---: |
| Handset down | 0.16 A |
| Ring | 0.20 A |
| Handset up | 0.37 A |

These values come from a multimeter, which can miss short peaks. The ESP32 needs an estimated 0.10–0.15 A more.
The total with the handset up is thus about 0.5 A. This is the limit of a USB 2.0 port. Use a port or a charger that supplies at least 1 A.
