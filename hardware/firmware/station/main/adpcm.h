// IMA ADPCM: 4 bits for each 16-bit sample.
#pragma once

#include <stddef.h>
#include <stdint.h>

// Each block starts with the decoder state, so a lost block does not damage the next one.
#define ADPCM_HEADER 4 // Predictor (int16, little-endian), step index, 0
#define ADPCM_SIZE(samples) (ADPCM_HEADER + (samples) / 2)

typedef struct {
    int predictor;
    int index;
} adpcm_t;

// count must be even. Write ADPCM_SIZE(count) bytes.
void adpcm_encode(adpcm_t *state, const int16_t *samples, size_t count, uint8_t *block);
// Return the number of samples, or 0 for an invalid block or a block with more than max samples.
size_t adpcm_decode(const uint8_t *block, size_t length, int16_t *samples, size_t max);
