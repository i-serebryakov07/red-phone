// The display, the push button and the volume knob. menu.c has the screens.
#pragma once

#include "call.h"
#include "link.h"

// Start the panel task. It calls ring_test and silence from its own context.
// The station works without the display.
void panel_start(void (*ring_test)(void), void (*silence)(void));

// Any task can call these. key is the new DTMF key.
void panel_set_key(char key);
void panel_set_phase(call_phase_t phase);
void panel_set_screen(const link_screen_t *screen);
