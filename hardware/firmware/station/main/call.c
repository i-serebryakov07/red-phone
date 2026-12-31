#include "call.h"

#define RING_TEST_US 5000000 // Two bursts
#define DIAL_US 3000000      // The Bridge waits this long for the next digit.

// A ring test replaces the state from the Bridge for a short time. A pickup or the button ends it.
static bool ring_test_runs(call_input_t *input, int64_t now)
{
    static int64_t end_us;
    if (input->ring_test) {
        input->ring_test = false;
        end_us = now + RING_TEST_US;
    }
    if (now >= end_us || input->handset_up || input->silence) {
        end_us = 0;
    }
    return end_us != 0;
}

// The button silences the ring until the Bridge ends it.
static bool ring_is_silent(const call_input_t *input, bool rings)
{
    static bool silent;
    silent = rings && (silent || input->silence);
    return silent;
}

// The first key stops the dial tone. The Bridge must change the tone to start it again.
static tone_t bridge_tone(const call_input_t *input)
{
    static tone_t last_tone;
    static uint8_t last_count;
    static bool dialed;
    if (input->tone != last_tone || !input->handset_up) {
        dialed = false;
    } else if (input->key_count != last_count) {
        dialed = true;
    }
    last_tone = input->tone;
    last_count = input->key_count;
    return input->tone == TONE_DIAL && dialed ? TONE_NONE : input->tone;
}

// The Bridge ends the dial tone at the first key, but the user continues to dial.
static bool user_dials(const call_input_t *input, int64_t now)
{
    static uint8_t last_count;
    static int64_t end_us;
    bool key = input->key_count != last_count;
    last_count = input->key_count;
    if (!input->connected || !input->handset_up) {
        end_us = 0;
        return false;
    }
    if (key && (input->tone == TONE_DIAL || now < end_us)) {
        end_us = now + DIAL_US;
    }
    return input->tone == TONE_DIAL || now < end_us;
}

call_output_t call_update(call_input_t *input, int64_t now)
{
    bool rings = input->connected && input->line == LINE_RING;
    bool silent = ring_is_silent(input, rings);
    bool tests = ring_test_runs(input, now);
    bool dials = user_dials(input, now);
    input->silence = false;
    // Without the Bridge the line stays on, so the user hears the busy tone.
    call_output_t output = {
        .line = input->connected ? input->line : LINE_FEED,
        .tone = input->connected ? bridge_tone(input) : TONE_BUSY,
    };
    if (tests) {
        output.line = LINE_RING;
    } else if (silent) {
        output.line = LINE_FEED;
    }
    if (input->handset_up) {
        output.phase = !input->connected ? CALL_NO_MAC : dials ? CALL_DIAL : CALL_TALK;
    } else {
        output.tone = TONE_NONE;
        output.phase = tests ? CALL_RING_TEST : silent ? CALL_SILENCED : rings ? CALL_RING : CALL_IDLE;
    }
    return output;
}
