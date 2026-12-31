// The link to the RedPhone Bridge through USB or Bluetooth. See docs/protocol.md.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "call.h"

#define LINK_MAX_SAMPLES 512 // In one sound packet
#define LINK_TEXT_ROWS 2
#define LINK_TEXT_COLUMNS 16

typedef enum { LINK_NONE, LINK_USB, LINK_BLE } link_type_t;

// Bridge to station. The older format ends after stop_count.
typedef struct __attribute__((packed)) {
    uint8_t line; // line_mode_t
    uint8_t send_audio;
    uint8_t stop_count; // A change discards the sound that waits for the DAC.
    uint8_t tone; // tone_t
} link_control_t;

typedef enum { AGENT_NONE, AGENT_CLAUDE, AGENT_CODEX } agent_t;

// Bridge to station: the text of the display. A text that starts with 0 means no text.
typedef struct __attribute__((packed)) {
    uint8_t agent; // agent_t
    uint8_t waits; // The figure of the agent runs in the second row.
    char rows[LINK_TEXT_ROWS][LINK_TEXT_COLUMNS]; // ASCII without a 0 at the end
} link_screen_t;

// Station to Bridge
typedef struct __attribute__((packed)) {
    uint8_t line; // line_mode_t
    uint8_t handset_up;
    uint8_t key_count; // It increases for each key press.
    char key;          // The last key
    uint16_t play_level; // Samples that wait for the DAC
    uint32_t uptime_ms;
    uint32_t audio_packets; // Received from the Mac
    uint32_t lost_packets;
    uint32_t bad_packets;
    uint32_t underruns;
    uint32_t lost_adc_blocks;
} link_status_t;

typedef struct {
    void (*control)(const link_control_t *control);
    void (*screen)(const link_screen_t *screen);
    void (*audio)(const int16_t *samples, size_t count);
} link_handlers_t;

void link_init(const link_handlers_t *handlers);

// Wait for data for a short time and call the handlers. Only one task can call this.
void link_poll(void);

// The connection that the Bridge uses now. It ends 3 s after the last control packet.
link_type_t link_active(void);

// Any task can send. All connections get the status. Only the active connection gets the sound.
void link_send_status(const link_status_t *status);
void link_send_audio(const int16_t *samples, size_t count);

uint32_t link_audio_packets(void);
uint32_t link_lost_packets(void);
uint32_t link_bad_packets(void);
