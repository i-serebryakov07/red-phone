#include "dtmf.h"

#include <math.h>

#define RATE_HZ 16000
#define PRESS_BLOCKS 2
#define RELEASE_BLOCKS 2
// Estimates. The keypad gave about 600 mV RMS and speech gave 63-97 mV RMS.
#define MIN_RMS 1500        // About 75 mV at GPIO 36
#define MIN_TONE_SHARE 0.7f // Part of the block energy in the two tones
#define MIN_GROUP_RATIO 6.0f // Power of the best tone against the next one in its group
#define MAX_TWIST 10.0f      // Power ratio between the two groups

static const int frequencies[8] = {697, 770, 852, 941, 1209, 1336, 1477, 1633};
static const char keys[4][5] = {"123A", "456B", "789C", "*0#D"};

static float tone_power(const int16_t *samples, int hz)
{
    float coefficient = 2 * cosf(2 * (float)M_PI * hz / RATE_HZ);
    float s1 = 0;
    float s2 = 0;
    for (int i = 0; i < DTMF_SAMPLES; ++i) {
        float s0 = samples[i] + coefficient * s1 - s2;
        s2 = s1;
        s1 = s0;
    }
    return s1 * s1 + s2 * s2 - coefficient * s1 * s2;
}

static int strongest(const float *power)
{
    int best = 0;
    for (int i = 1; i < 4; ++i) {
        if (power[i] > power[best]) {
            best = i;
        }
    }
    for (int i = 0; i < 4; ++i) {
        if (i != best && power[best] < MIN_GROUP_RATIO * power[i]) {
            return -1;
        }
    }
    return best;
}

static char detect(const int16_t *samples)
{
    float energy = 0;
    for (int i = 0; i < DTMF_SAMPLES; ++i) {
        energy += (float)samples[i] * samples[i];
    }
    if (energy < (float)MIN_RMS * MIN_RMS * DTMF_SAMPLES) {
        return 0;
    }
    float power[8];
    for (int i = 0; i < 8; ++i) {
        power[i] = tone_power(samples, frequencies[i]);
    }
    int row = strongest(power);
    int column = strongest(power + 4);
    if (row < 0 || column < 0) {
        return 0;
    }
    float low = power[row];
    float high = power[4 + column];
    if (low > MAX_TWIST * high || high > MAX_TWIST * low ||
        (low + high) * 2 / DTMF_SAMPLES < MIN_TONE_SHARE * energy) {
        return 0;
    }
    return keys[row][column];
}

char dtmf_process(const int16_t *samples)
{
    static char candidate;
    static char pressed;
    static int same;
    static int silent;
    char key = detect(samples);
    same = key && key == candidate ? same + 1 : 1;
    candidate = key;
    if (pressed) {
        silent = key == pressed ? 0 : silent + 1;
        if (silent >= RELEASE_BLOCKS) {
            pressed = 0;
        }
    }
    if (key && !pressed && same >= PRESS_BLOCKS) {
        pressed = key;
        silent = 0;
        return key;
    }
    return 0;
}
