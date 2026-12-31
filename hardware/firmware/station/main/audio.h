// 16 kHz mono sound: GPIO 36 from the phone, GPIO 25 to the phone.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "call.h"

#define AUDIO_FRAME_SAMPLES 320 // 20 ms

// Put GPIO 25 at mid-scale and keep it there until sound arrives.
// The interrupt runs on the core of the caller. Keep it away from the radio on core 0.
void audio_init_output(void);
void audio_init_input(void);

// Set the gain for the sound from audio_play, from 0 to 1. The tones do not change.
void audio_set_gain(float gain);

void audio_play(const int16_t *samples, size_t count);
void audio_stop_play(void);
size_t audio_play_level(void);
uint32_t audio_underruns(void);
// The station makes the tone itself. Sound from audio_play replaces it for a time.
void audio_set_tone(tone_t tone);

// Wait for the next frame from the phone.
void audio_read_frame(int16_t *frame);
uint32_t audio_lost_blocks(void);
