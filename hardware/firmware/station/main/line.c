// The timer callback owns the line state.

#include "line.h"

#include "board.h"
#include "esp_check.h"
#include "esp_timer.h"

#define RING_HZ 35
#define RING_PAUSE_US 3000000
#define RING_TOTAL_US 120000000 // A safety limit. The Bridge stops the ring after 30 s.
#define RING_SETTLE_US 50000   // Wait after a burst before the pause reads HOOK.
#define RING_PICKUP_SAMPLES 10 // Consecutive low samples, second halves only.
#define SAMPLE_US 1000
#define DEBOUNCE_SAMPLES 10

static enum { OFF, FEED, BURST, PAUSE } state = OFF;
static esp_timer_handle_t timer;
static volatile line_mode_t requested = LINE_OFF;
static line_mode_t applied = LINE_OFF;
static volatile line_mode_t mode = LINE_OFF;
static volatile bool handset_up;
static int64_t ring_start_us;
static int64_t pause_start_us;
static int half_samples;
static int half_sample;
static int half_periods;
static int low_run;
static int hook_run;

static void set_polarity(bool in1_high)
{
    gpio_set_level(in1_high ? PIN_IN2 : PIN_IN1, 0);
    gpio_set_level(in1_high ? PIN_IN1 : PIN_IN2, 1);
}

static void enter_off(void)
{
    gpio_set_level(PIN_ENA, 0);
    gpio_set_level(PIN_IN1, 0);
    gpio_set_level(PIN_IN2, 0);
    state = OFF;
    mode = LINE_OFF;
    handset_up = false;
    hook_run = 0;
    esp_timer_restart(timer, SAMPLE_US);
}

static void enter_dc(bool pause)
{
    set_polarity(true);
    gpio_set_level(PIN_ENA, 1);
    state = pause ? PAUSE : FEED;
    mode = pause ? LINE_RING : LINE_FEED;
    hook_run = 0;
    esp_timer_restart(timer, SAMPLE_US);
}

static void enter_burst(void)
{
    // The odd half-periods have IN1 high. The last one thus continues into the feed.
    set_polarity(false);
    gpio_set_level(PIN_ENA, 1);
    state = BURST;
    mode = LINE_RING;
    int half_us = 500000 / RING_HZ;
    half_samples = (half_us + SAMPLE_US / 2) / SAMPLE_US;
    half_sample = 0;
    half_periods = 0;
    low_run = 0;
    esp_timer_restart(timer, half_us / half_samples);
}

static bool hook_changed(bool up)
{
    if (up == handset_up) {
        hook_run = 0;
        return false;
    }
    if (++hook_run <= DEBOUNCE_SAMPLES) {
        return false;
    }
    handset_up = up;
    hook_run = 0;
    return true;
}

static void sample_burst(bool up, int64_t now)
{
    if (2 * ++half_sample > half_samples) {
        low_run = up ? low_run + 1 : 0;
        if (low_run >= RING_PICKUP_SAMPLES) {
            enter_dc(false);
            handset_up = true;
            return;
        }
    }
    if (half_sample < half_samples) {
        return;
    }
    half_sample = 0;
    if (++half_periods < 2 * RING_HZ) { // One burst takes 1 s.
        set_polarity(half_periods % 2);
        return;
    }
    enter_dc(true);
    pause_start_us = now;
}

static void on_timer(void *arg)
{
    int64_t now = esp_timer_get_time();
    bool up = !gpio_get_level(PIN_HOOK);
    line_mode_t next = requested;
    if (next != applied) {
        applied = next;
        if (next == LINE_OFF) {
            enter_off();
        } else if (next == LINE_RING && !handset_up) {
            ring_start_us = now;
            enter_burst();
        } else if (state != FEED) {
            enter_dc(false);
        }
        return;
    }
    if ((state == BURST || state == PAUSE) && now - ring_start_us >= RING_TOTAL_US) {
        enter_dc(false);
        return;
    }
    switch (state) {
    case OFF:
        break;
    case FEED:
        hook_changed(up);
        break;
    case BURST:
        sample_burst(up, now);
        break;
    case PAUSE:
        if (now - pause_start_us < RING_SETTLE_US) {
            break;
        }
        if (hook_changed(up)) {
            enter_dc(false);
        } else if (now - pause_start_us >= RING_PAUSE_US) {
            enter_burst();
        }
        break;
    }
}

static void configure_output(gpio_num_t pin)
{
    const gpio_config_t config = {.pin_bit_mask = 1ULL << pin, .mode = GPIO_MODE_OUTPUT};
    ESP_ERROR_CHECK(gpio_set_level(pin, 0));
    ESP_ERROR_CHECK(gpio_config(&config));
}

void line_init(void)
{
    configure_output(PIN_ENA);
    configure_output(PIN_IN1);
    configure_output(PIN_IN2);
    const gpio_config_t hook = {.pin_bit_mask = 1ULL << PIN_HOOK, .mode = GPIO_MODE_INPUT};
    ESP_ERROR_CHECK(gpio_config(&hook));
}

void line_start(void)
{
    const esp_timer_create_args_t config = {.callback = on_timer, .name = "line"};
    ESP_ERROR_CHECK(esp_timer_create(&config, &timer));
    ESP_ERROR_CHECK(esp_timer_start_periodic(timer, SAMPLE_US));
}

void line_request(line_mode_t next)
{
    requested = next;
}

line_mode_t line_mode(void)
{
    return mode;
}

bool line_handset_up(void)
{
    return handset_up;
}
