// The task has a low priority, so I2C never delays the line or the sound.

#include "panel.h"

#include <stdbool.h>

#include "audio.h"
#include "ble.h"
#include "board.h"
#include "esp_check.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "lcd.h"
#include "line.h"
#include "link.h"
#include "menu.h"
#include "volume.h"

#define POLL_MS 10
#define DEBOUNCE_POLLS 3
#define HOLD_POLLS 70      // 0.7 s
#define DRAW_POLLS 10      // 100 ms
#define PROBE_POLLS 100    // 1 s
#define REFRESH_POLLS 1000 // 10 s

static void (*on_ring_test)(void);
static void (*on_silence)(void);
static volatile call_phase_t phase;
static volatile char last_key;
static volatile uint8_t key_count;
static link_screen_t text;
static portMUX_TYPE text_lock = portMUX_INITIALIZER_UNLOCKED; // Two cores use the text.

static const char *start_cause(void)
{
    switch (esp_reset_reason()) {
    case ESP_RST_POWERON:
        return "power on";
    case ESP_RST_BROWNOUT:
        return "low volt";
    case ESP_RST_SW:
        return "software";
    case ESP_RST_PANIC:
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:
        return "crash";
    default:
        return "other";
    }
}

static menu_input_t read_input(void)
{
    portENTER_CRITICAL(&text_lock);
    link_screen_t new_text = text;
    portEXIT_CRITICAL(&text_lock);
    return (menu_input_t){
        .now_us = esp_timer_get_time(),
        .phase = phase,
        .line = line_mode(),
        .handset_up = line_handset_up(),
        .key_count = key_count,
        .key = last_key,
        .link = link_active(),
        .bluetooth_on = ble_enabled(),
        .bluetooth = ble_state(),
        .paired = ble_paired(),
        .code = ble_code(),
        .volume_turned = volume_poll(),
        .volume = volume_level(),
        .lost_packets = link_lost_packets(),
        .bad_packets = link_bad_packets(),
        .underruns = audio_underruns(),
        .lost_adc_blocks = audio_lost_blocks(),
        .start_cause = start_cause(),
        .text = new_text,
        .seed = esp_random(),
    };
}

// The long press acts while the button is down. The short press acts at the release.
static press_t poll_button(void)
{
    static bool pressed;
    static bool ignore = true; // Ignore a button that is down at the start.
    static int changed;
    static int held;
    bool down = !gpio_get_level(PIN_BUTTON);
    changed = down == pressed ? 0 : changed + 1;
    if (changed >= DEBOUNCE_POLLS) {
        pressed = down;
        changed = 0;
        if (!pressed) {
            press_t press = ignore ? PRESS_NONE : PRESS_SHORT;
            ignore = false;
            return press;
        }
        held = 0;
    } else if (!pressed && !down) {
        ignore = false;
    } else if (pressed && !ignore && ++held >= HOLD_POLLS) {
        ignore = true;
        return PRESS_LONG;
    }
    return PRESS_NONE;
}

static void act(menu_action_t action)
{
    switch (action) {
    case MENU_NONE:
        break;
    case MENU_SILENCE:
        on_silence();
        break;
    case MENU_RING_TEST:
        on_ring_test();
        break;
    case MENU_BLUETOOTH:
        ble_set_enabled(!ble_enabled());
        break;
    case MENU_FORGET_MAC:
        ble_forget();
        break;
    }
}

static void run_panel(void *arg)
{
    lcd_init();
    menu_screen_t screen;
    for (unsigned poll = 0, drawn = 0;; ++poll) {
        menu_input_t input = read_input();
        act(menu_update(&input, poll_button()));
        bool found = poll % PROBE_POLLS == 0 && lcd_find();
        if (found || poll % DRAW_POLLS == 0) {
            menu_render(&input, &screen);
            bool refresh = found || poll - drawn >= REFRESH_POLLS;
            if (refresh) {
                drawn = poll;
            }
            lcd_draw(screen.glyphs, screen.rows, screen.light, refresh);
        }
        vTaskDelay(pdMS_TO_TICKS(POLL_MS));
    }
}

void panel_start(void (*ring_test)(void), void (*silence)(void))
{
    on_ring_test = ring_test;
    on_silence = silence;
    const gpio_config_t button = {
        .pin_bit_mask = 1ULL << PIN_BUTTON,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&button));
    volume_init();
    xTaskCreatePinnedToCore(run_panel, "panel", 4096, NULL, 1, NULL, 0);
}

void panel_set_key(char key)
{
    last_key = key;
    ++key_count;
}

void panel_set_phase(call_phase_t new_phase)
{
    phase = new_phase;
}

void panel_set_screen(const link_screen_t *screen)
{
    portENTER_CRITICAL(&text_lock);
    text = *screen;
    portEXIT_CRITICAL(&text_lock);
}
