#include "adpcm.h"

#define MAX_INDEX 88

static const int16_t steps[MAX_INDEX + 1] = {
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97,
    107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
    876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871,
    5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
    27086, 29794, 32767,
};
static const int8_t index_changes[8] = {-1, -1, -1, -1, 2, 4, 6, 8};

static int clamp(int value, int low, int high)
{
    return value < low ? low : value > high ? high : value;
}

// Both sides use this step, so the encoder knows the output of the decoder.
static void apply(adpcm_t *state, int code)
{
    int step = steps[state->index];
    int change = step >> 3;
    if (code & 4) {
        change += step;
    }
    if (code & 2) {
        change += step >> 1;
    }
    if (code & 1) {
        change += step >> 2;
    }
    state->predictor = clamp(state->predictor + (code & 8 ? -change : change), INT16_MIN, INT16_MAX);
    state->index = clamp(state->index + index_changes[code & 7], 0, MAX_INDEX);
}

static int encode_sample(adpcm_t *state, int sample)
{
    int step = steps[state->index];
    int rest = sample - state->predictor;
    int code = 0;
    if (rest < 0) {
        code = 8;
        rest = -rest;
    }
    for (int bit = 4; bit; bit >>= 1, step >>= 1) {
        if (rest >= step) {
            code |= bit;
            rest -= step;
        }
    }
    apply(state, code);
    return code;
}

void adpcm_encode(adpcm_t *state, const int16_t *samples, size_t count, uint8_t *block)
{
    block[0] = state->predictor;
    block[1] = state->predictor >> 8;
    block[2] = state->index;
    block[3] = 0;
    for (size_t i = 0; i < count; i += 2) {
        int first = encode_sample(state, samples[i]);
        block[ADPCM_HEADER + i / 2] = first << 4 | encode_sample(state, samples[i + 1]);
    }
}

size_t adpcm_decode(const uint8_t *block, size_t length, int16_t *samples, size_t max)
{
    if (length < ADPCM_HEADER || block[2] > MAX_INDEX || 2 * (length - ADPCM_HEADER) > max) {
        return 0;
    }
    adpcm_t state = {.predictor = (int16_t)(block[0] | block[1] << 8), .index = block[2]};
    size_t count = 0;
    for (size_t i = ADPCM_HEADER; i < length; ++i) {
        apply(&state, block[i] >> 4);
        samples[count++] = state.predictor;
        apply(&state, block[i] & 15);
        samples[count++] = state.predictor;
    }
    return count;
}
