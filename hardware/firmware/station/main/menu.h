// The screens on the display and the meaning of the button. This file has no hardware access.
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "ble.h"
#include "call.h"
#include "lcd.h"
#include "link.h"

typedef enum { PRESS_NONE, PRESS_SHORT, PRESS_LONG } press_t;

// What the station must do after a press
typedef enum { MENU_NONE, MENU_SILENCE, MENU_RING_TEST, MENU_BLUETOOTH, MENU_FORGET_MAC } menu_action_t;

typedef struct {
    int64_t now_us;
    call_phase_t phase;
    line_mode_t line;
    bool handset_up;
    char key;          // The last DTMF key, or 0
    uint8_t key_count; // It increases for each key press.
    link_type_t link;
    bool bluetooth_on;
    ble_state_t bluetooth;
    bool paired;
    unsigned code;
    int volume;
    bool volume_turned; // Since the last update
    uint32_t lost_packets;
    uint32_t bad_packets;
    uint32_t underruns;
    uint32_t lost_adc_blocks;
    const char *start_cause;
    link_screen_t text; // From the Bridge
    uint32_t seed;      // A random number for the screensaver
} menu_input_t;

typedef struct {
    const lcd_glyphs_t *glyphs; // The rows use these characters.
    char rows[LCD_ROWS][LCD_COLUMNS + 1];
    bool light;
} menu_screen_t;

// Call this often. It returns the action of the press.
menu_action_t menu_update(const menu_input_t *input, press_t press);
void menu_render(const menu_input_t *input, menu_screen_t *screen);
