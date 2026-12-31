// Station firmware: the phone line, the sound and the link to the RedPhone Bridge.
// See hardware/firmware/README.md for the structure and docs/protocol.md for the packets.

#include "audio.h"
#include "call.h"
#include "dtmf.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "line.h"
#include "link.h"
#include "panel.h"

#define STATUS_US 100000
#define TASK_STACK 6144 // Both tasks call the Bluetooth stack.

static link_control_t control; // The last one from the Bridge. Only the control task uses it.
static volatile bool send_audio;
static volatile bool ring_test_requested;
static volatile bool silence_requested;
static volatile uint8_t key_count;
static volatile char last_key;

static void on_control(const link_control_t *next)
{
    static int stop_count = -1;
    if (stop_count >= 0 && stop_count != next->stop_count) {
        audio_stop_play();
    }
    stop_count = next->stop_count;
    control = *next;
}

static void send_status(void)
{
    const link_status_t status = {
        .line = line_mode(),
        .handset_up = line_handset_up(),
        .key_count = key_count,
        .key = last_key,
        .play_level = audio_play_level(),
        .uptime_ms = esp_timer_get_time() / 1000,
        .audio_packets = link_audio_packets(),
        .lost_packets = link_lost_packets(),
        .bad_packets = link_bad_packets(),
        .underruns = audio_underruns(),
        .lost_adc_blocks = audio_lost_blocks(),
    };
    link_send_status(&status);
}

static void update_phone(int64_t now)
{
    static call_input_t input;
    input.connected = link_active() != LINK_NONE;
    if (control.line <= LINE_RING) {
        input.line = control.line;
    }
    input.tone = control.tone <= TONE_BUSY ? control.tone : TONE_NONE;
    input.handset_up = line_handset_up();
    input.key_count = key_count;
    if (ring_test_requested) {
        ring_test_requested = false;
        input.ring_test = true;
    }
    if (silence_requested) {
        silence_requested = false;
        input.silence = true;
    }
    call_output_t output = call_update(&input, now);
    line_request(output.line);
    audio_set_tone(output.tone);
    panel_set_phase(output.phase);
    send_audio = input.connected && control.send_audio;
}

static void run_control(void *arg)
{
    int64_t status_us = 0;
    int last_state = -1;
    while (true) {
        link_poll();
        int64_t now = esp_timer_get_time();
        update_phone(now);
        int state = line_mode() | line_handset_up() << 4 | key_count << 8;
        if (state != last_state || now - status_us >= STATUS_US) {
            last_state = state;
            status_us = now;
            send_status();
        }
    }
}

static void run_audio(void *arg)
{
    static int16_t frame[AUDIO_FRAME_SAMPLES];
    _Static_assert(DTMF_SAMPLES == AUDIO_FRAME_SAMPLES, "One DTMF block is one frame");
    audio_init_input();
    while (true) {
        audio_read_frame(frame);
        char key = line_handset_up() ? dtmf_process(frame) : 0;
        if (key) {
            last_key = key;
            ++key_count;
            panel_set_key(key);
        }
        if (send_audio) {
            link_send_audio(frame, AUDIO_FRAME_SAMPLES);
        }
    }
}

static void request_ring_test(void)
{
    ring_test_requested = true;
}

static void request_silence(void)
{
    silence_requested = true;
}

// This task runs on core 1, so the interrupts of the sound and the UART also run there.
// The radio and the display use core 0.
void app_main(void)
{
    line_init(); // Turn the line off first.
    audio_init_output();
    esp_log_level_set("*", ESP_LOG_NONE); // Keep text out of the packets.
    link_init(&(link_handlers_t){.control = on_control, .screen = panel_set_screen, .audio = audio_play});
    line_start();
    xTaskCreatePinnedToCore(run_control, "control", TASK_STACK, NULL, 10, NULL, 1);
    xTaskCreatePinnedToCore(run_audio, "audio", TASK_STACK, NULL, 11, NULL, 1);
    panel_start(request_ring_test, request_silence);
}
