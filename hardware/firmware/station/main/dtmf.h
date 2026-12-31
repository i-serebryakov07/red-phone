// DTMF key detector for 16 kHz samples.
#pragma once

#include <stdint.h>

#define DTMF_SAMPLES 320 // 20 ms

// Give consecutive blocks of DTMF_SAMPLES. Return a key one time for each press, or 0.
char dtmf_process(const int16_t *samples);
