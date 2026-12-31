# RedPhone firmware

The [station firmware](station/) runs on a classic ESP32. It controls the line, the ring, the audio, the keys, the display and the link to the Mac.
It uses ESP-IDF 6.1.1.

## Build and flash

Install [ESP-IDF 6.1.1](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32/get-started/index.html) for the target `esp32`.

> [!CAUTION]
> Turn off the [power switch](../station/build.md#power-switch) of the station before you flash the board.
> Wait until the 30 V supply is below 1 V. The firmware turns the line voltage on after each start.

Connect the board. Find its port with `ls /dev/cu.usbserial-*`. Replace the port in the last command.

```sh
source ~/esp/esp-idf-v6.1.1/export.sh
cd hardware/firmware/station
idf.py build
idf.py -p /dev/cu.usbserial-0001 -b 115200 flash
```

Use 115200 baud. Higher speeds failed on the test Mac.

## Use the button and the display

| Screen | Content | Hold for 0.7 s |
| --- | --- | --- |
| Main | Connection, dialed number or the text from the Bridge | No action |
| `Bluetooth` | On or off | Change the setting |
| `Ring test` | — | Ring for 5 s |
| `Paired Mac` | Yes or no | Ask for a confirmation, then remove the paired Mac |
| `System info` | — | Open or close the line, error and time pages |

- **Short press.** The display shows the next screen. After 15 s, the main screen comes back.
- **Ring.** A press silences the ring. You can still pick up the handset.
- **Handset up.** The station does not change a setting. The display shows `Hang up first`.
- **Pairing.** The display shows a six-digit code. `New Mac found` means that the station refused a second Mac.
- **Screensaver.** It starts after 1 min. The display goes off after 6 min.
- **No Mac.** The phone plays the busy tone when you pick up the handset.
- **Start cause.** On the time page, `low volt` means that the supply was too low. `crash` means a firmware fault.

## Structure

| File in [`station/main/`](station/main/) | Task |
| --- | --- |
| `main.c` | Start order, the control task and the audio task |
| `board.h` | Pins |
| `call.c` | Rules for the line state and the tones |
| `line.c` | Feed, ring and hook detector |
| `audio.c` | ADC, DAC, dial tone and busy tone |
| `dtmf.c` | Key detector |
| `link.c` | Selection of USB or Bluetooth, and the packet types |
| `packet.c`, `adpcm.c` | Packet format and sound compression |
| `usb.c`, `ble.c` | Bytes on the UART and on Bluetooth |
| `menu.c` | Screens and the meaning of the button |
| `panel.c`, `lcd.c` | Panel task, button and display driver |
| `volume.c` | Optional volume knob and the stored level |

The control task and the audio task use core 1. The radio and the display use core 0.
The [station protocol](../../docs/protocol.md#station-protocol) is the interface between the firmware and the Bridge.

## Test without the board

This test compiles the hardware-independent files on the Mac. It compares the protocol with the Bridge code.

```sh
cd software
uv run --locked pytest -q ../hardware/firmware/station/test
```
