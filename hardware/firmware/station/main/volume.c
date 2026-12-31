#include "volume.h"

#include <math.h>
#include <stdint.h>
#include <stdlib.h>

#include "audio.h"
#include "board.h"
#include "driver/pulse_cnt.h"
#include "esp_check.h"
#include "line.h"
#include "nvs.h"

#define STEP_DB 2.5f        // Level 1 is 22.5 dB below the maximum.
#define COUNTS_PER_CLICK 4  // One full period of CLK and DT
#define COUNT_LIMIT 1000    // The counter starts again at 0 here.
#define GLITCH_NS 10000

static pcnt_unit_handle_t counter;
static nvs_handle_t storage;
static bool storage_open;
static int level = VOLUME_MAX;
static int saved_level = VOLUME_MAX;

static void apply(void)
{
    audio_set_gain(powf(10, (level - VOLUME_MAX) * STEP_DB / 20));
}

// A flash write stops the sound interrupt. Wait until the user hangs up and the ring stops.
static void save(void)
{
    if (level == saved_level || line_handset_up() || line_mode() == LINE_RING) {
        return;
    }
    saved_level = level; // Do not try again after an error. The level is not critical.
    if (storage_open && nvs_set_u8(storage, "level", level) == ESP_OK) {
        nvs_commit(storage);
    }
}

void volume_init(void)
{
    uint8_t stored;
    storage_open = nvs_open("volume", NVS_READWRITE, &storage) == ESP_OK;
    if (storage_open && nvs_get_u8(storage, "level", &stored) == ESP_OK && stored >= 1 && stored <= VOLUME_MAX) {
        level = saved_level = stored;
    }
    apply();

    const pcnt_unit_config_t unit = {.low_limit = -COUNT_LIMIT, .high_limit = COUNT_LIMIT};
    ESP_ERROR_CHECK(pcnt_new_unit(&unit, &counter));
    const pcnt_glitch_filter_config_t filter = {.max_glitch_ns = GLITCH_NS};
    ESP_ERROR_CHECK(pcnt_unit_set_glitch_filter(counter, &filter));

    pcnt_channel_handle_t clk;
    pcnt_channel_handle_t dt;
    const pcnt_chan_config_t clk_pins = {.edge_gpio_num = PIN_KNOB_CLK, .level_gpio_num = PIN_KNOB_DT};
    const pcnt_chan_config_t dt_pins = {.edge_gpio_num = PIN_KNOB_DT, .level_gpio_num = PIN_KNOB_CLK};
    ESP_ERROR_CHECK(pcnt_new_channel(counter, &clk_pins, &clk));
    ESP_ERROR_CHECK(pcnt_new_channel(counter, &dt_pins, &dt));
    // Contact bounce gives equal counts in both directions.
    ESP_ERROR_CHECK(pcnt_channel_set_edge_action(clk, PCNT_CHANNEL_EDGE_ACTION_DECREASE,
                                                 PCNT_CHANNEL_EDGE_ACTION_INCREASE));
    ESP_ERROR_CHECK(pcnt_channel_set_edge_action(dt, PCNT_CHANNEL_EDGE_ACTION_INCREASE,
                                                 PCNT_CHANNEL_EDGE_ACTION_DECREASE));
    ESP_ERROR_CHECK(pcnt_channel_set_level_action(clk, PCNT_CHANNEL_LEVEL_ACTION_KEEP,
                                                  PCNT_CHANNEL_LEVEL_ACTION_INVERSE));
    ESP_ERROR_CHECK(pcnt_channel_set_level_action(dt, PCNT_CHANNEL_LEVEL_ACTION_KEEP,
                                                  PCNT_CHANNEL_LEVEL_ACTION_INVERSE));
    // The module has its own resistors. These keep the inputs quiet without the module.
    ESP_ERROR_CHECK(gpio_set_pull_mode(PIN_KNOB_CLK, GPIO_PULLUP_ONLY));
    ESP_ERROR_CHECK(gpio_set_pull_mode(PIN_KNOB_DT, GPIO_PULLUP_ONLY));

    ESP_ERROR_CHECK(pcnt_unit_enable(counter));
    ESP_ERROR_CHECK(pcnt_unit_clear_count(counter));
    ESP_ERROR_CHECK(pcnt_unit_start(counter));
}

bool volume_poll(void)
{
    static int last_count;
    static int turned; // Counts that do not make a full click yet
    int count;
    ESP_ERROR_CHECK(pcnt_unit_get_count(counter, &count));
    int change = count - last_count;
    last_count = count;
    if (abs(change) > COUNT_LIMIT / 2) {
        change += change < 0 ? COUNT_LIMIT : -COUNT_LIMIT;
    }
    turned += change;
    int clicks = turned / COUNTS_PER_CLICK;
    turned -= clicks * COUNTS_PER_CLICK;
    if (clicks) {
        int next = level + clicks;
        level = next < 1 ? 1 : next > VOLUME_MAX ? VOLUME_MAX : next;
        apply();
    }
    save();
    return clicks != 0;
}

int volume_level(void)
{
    return level;
}
