// The rules of the phone: which line state and which tone the user gets now.
#pragma once

#include <stdbool.h>
#include <stdint.h>

// The protocol uses these values. See docs/protocol.md.
typedef enum { LINE_OFF, LINE_FEED, LINE_RING } line_mode_t;
typedef enum { TONE_NONE, TONE_DIAL, TONE_BUSY } tone_t;

typedef struct {
    bool connected; // The Bridge sends control packets.
    line_mode_t line; // From the Bridge
    tone_t tone;      // From the Bridge
    bool handset_up;
    uint8_t key_count; // It increases for each key press.
    bool ring_test;    // Start a ring test. call_update clears it.
    bool silence;      // Stop the current ring. call_update clears it.
} call_input_t;

// What the user does with the phone now. The display shows it.
typedef enum {
    CALL_IDLE,
    CALL_RING,
    CALL_SILENCED, // The Bridge still calls, but the phone does not ring.
    CALL_RING_TEST,
    CALL_NO_MAC, // The handset is up without the Bridge.
    CALL_DIAL,
    CALL_TALK,
} call_phase_t;

typedef struct {
    line_mode_t line;
    tone_t tone;
    call_phase_t phase;
} call_output_t;

call_output_t call_update(call_input_t *input, int64_t now_us);
