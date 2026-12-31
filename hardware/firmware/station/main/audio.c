#include "audio.h"

#include <math.h>
#include <string.h>

#include "driver/dac_oneshot.h"
#include "driver/gptimer.h"
#include "esp_adc/adc_continuous.h"
#include "esp_check.h"
#include "freertos/FreeRTOS.h"

#define DAC_TIMER_HZ 10000000
#define DAC_RATE_HZ 16000
#define DAC_MID 128
#define DAC_PEAK 70 // Codes 58-198, the limit of the LM2904P

#define ADC_RATE_HZ 32000 // The ESP32 driver does not accept less than 20 kHz.
#define ADC_BLOCK_SAMPLES (2 * AUDIO_FRAME_SAMPLES)
#define FILTER_TAPS 7
#define DC_SHIFT 9 // High-pass at about 5 Hz

#define PLAY_SAMPLES 8192 // 512 ms. A power of two.

#define GAIN_BITS 15

#define TONE_HZ 425
#define TONE_LEVEL 3300 // About 0.09 V peak. A louder tone can disturb the key detector.
#define BUSY_SAMPLES (DAC_RATE_HZ * 35 / 100) // The busy tone is on for 0.35 s and off for 0.35 s.
#define SINE_BITS 8

static dac_oneshot_handle_t dac;
static int16_t play_buffer[PLAY_SAMPLES];
static uint32_t play_head; // The link task writes it.
static uint32_t play_tail; // The interrupt writes it.
static bool play_discard;
static volatile uint32_t underruns;
static volatile tone_t tone;
static volatile int32_t play_gain = 1 << GAIN_BITS;
static int16_t sine[1 << SINE_BITS];

static adc_continuous_handle_t adc;
static volatile uint32_t lost_blocks;

static int next_tone_sample(void)
{
    static uint32_t phase;
    static uint32_t time;
    static tone_t last_tone;
    tone_t now = tone;
    if (now != last_tone) {
        last_tone = now;
        phase = time = 0;
    }
    if (now == TONE_NONE || (now == TONE_BUSY && time++ / BUSY_SAMPLES % 2)) {
        return 0;
    }
    phase += (uint32_t)(((uint64_t)TONE_HZ << 32) / DAC_RATE_HZ);
    return sine[phase >> (32 - SINE_BITS)];
}

static bool write_dac_sample(gptimer_handle_t timer, const gptimer_alarm_event_data_t *data, void *arg)
{
    static int last_code = DAC_MID;
    static int error;
    static bool playing;
    uint32_t tail = play_tail;
    uint32_t head = __atomic_load_n(&play_head, __ATOMIC_ACQUIRE);
    if (__atomic_exchange_n(&play_discard, false, __ATOMIC_ACQ_REL)) {
        tail = head;
        playing = false;
    }
    int sample;
    if (tail != head) {
        sample = play_buffer[tail++ % PLAY_SAMPLES] * play_gain / (1 << GAIN_BITS);
        playing = true;
    } else {
        if (playing) {
            ++underruns; // The end of each sound also counts.
            playing = false;
        }
        sample = next_tone_sample();
    }
    int code = DAC_MID;
    if (sample) {
        // Carry the rounding error to the next sample. This moves the noise of the 8-bit DAC up in frequency.
        int value = sample * DAC_PEAK + error;
        int step = (value + (1 << 14)) >> 15;
        error = value - (step << 15);
        code = DAC_MID + (step > DAC_PEAK ? DAC_PEAK : step < -DAC_PEAK ? -DAC_PEAK : step);
    }
    __atomic_store_n(&play_tail, tail, __ATOMIC_RELEASE);
    if (code != last_code) {
        dac_oneshot_output_voltage(dac, code);
        last_code = code;
    }
    return false;
}

void audio_play(const int16_t *samples, size_t count)
{
    uint32_t head = play_head;
    size_t space = PLAY_SAMPLES - (head - __atomic_load_n(&play_tail, __ATOMIC_ACQUIRE));
    if (count > space) {
        count = space;
    }
    for (size_t i = 0; i < count; ++i) {
        play_buffer[(head + i) % PLAY_SAMPLES] = samples[i];
    }
    __atomic_store_n(&play_head, head + count, __ATOMIC_RELEASE);
}

void audio_set_gain(float gain)
{
    play_gain = lroundf(gain * (1 << GAIN_BITS));
}

void audio_set_tone(tone_t next)
{
    tone = next;
}

void audio_stop_play(void)
{
    __atomic_store_n(&play_discard, true, __ATOMIC_RELEASE);
}

size_t audio_play_level(void)
{
    return __atomic_load_n(&play_head, __ATOMIC_ACQUIRE) - __atomic_load_n(&play_tail, __ATOMIC_ACQUIRE);
}

uint32_t audio_underruns(void)
{
    return underruns;
}

void audio_init_output(void)
{
    for (int i = 0; i < 1 << SINE_BITS; ++i) {
        sine[i] = lroundf(TONE_LEVEL * sinf(2 * (float)M_PI * i / (1 << SINE_BITS)));
    }
    const dac_oneshot_config_t config = {.chan_id = DAC_CHAN_0}; // GPIO 25
    ESP_ERROR_CHECK(dac_oneshot_new_channel(&config, &dac));
    ESP_ERROR_CHECK(dac_oneshot_output_voltage(dac, DAC_MID));

    gptimer_handle_t timer;
    const gptimer_config_t timer_config = {
        .clk_src = GPTIMER_CLK_SRC_DEFAULT,
        .direction = GPTIMER_COUNT_UP,
        .resolution_hz = DAC_TIMER_HZ,
    };
    const gptimer_alarm_config_t alarm = {
        .alarm_count = DAC_TIMER_HZ / DAC_RATE_HZ,
        .flags.auto_reload_on_alarm = true,
    };
    const gptimer_event_callbacks_t callbacks = {.on_alarm = write_dac_sample};
    ESP_ERROR_CHECK(gptimer_new_timer(&timer_config, &timer));
    ESP_ERROR_CHECK(gptimer_set_alarm_action(timer, &alarm));
    ESP_ERROR_CHECK(gptimer_register_event_callbacks(timer, &callbacks, NULL));
    ESP_ERROR_CHECK(gptimer_enable(timer));
    ESP_ERROR_CHECK(gptimer_start(timer));
}

static bool note_overflow(adc_continuous_handle_t handle, const adc_continuous_evt_data_t *data, void *arg)
{
    ++lost_blocks;
    return false;
}

void audio_init_input(void)
{
    const adc_continuous_handle_cfg_t buffers = {
        .max_store_buf_size = 6 * ADC_BLOCK_SAMPLES * SOC_ADC_DIGI_RESULT_BYTES,
        .conv_frame_size = ADC_BLOCK_SAMPLES / 2 * SOC_ADC_DIGI_RESULT_BYTES,
    };
    ESP_ERROR_CHECK(adc_continuous_new_handle(&buffers, &adc));
    adc_digi_pattern_config_t pattern = {
        .atten = ADC_ATTEN_DB_12,
        .channel = ADC_CHANNEL_0, // GPIO 36
        .unit = ADC_UNIT_1,
        .bit_width = ADC_BITWIDTH_12,
    };
    const adc_continuous_config_t config = {
        .pattern_num = 1,
        .adc_pattern = &pattern,
        .sample_freq_hz = ADC_RATE_HZ,
        .conv_mode = ADC_CONV_SINGLE_UNIT_1,
    };
    ESP_ERROR_CHECK(adc_continuous_config(adc, &config));
    const adc_continuous_evt_cbs_t callbacks = {.on_pool_ovf = note_overflow};
    ESP_ERROR_CHECK(adc_continuous_register_event_callbacks(adc, &callbacks, NULL));
    ESP_ERROR_CHECK(adc_continuous_start(adc));
}

uint32_t audio_lost_blocks(void)
{
    return lost_blocks;
}

void audio_read_frame(int16_t *frame)
{
    // The first samples come from the end of the previous block.
    static int32_t input[FILTER_TAPS - 1 + ADC_BLOCK_SAMPLES];
    static adc_digi_output_data_t block[ADC_BLOCK_SAMPLES];
    static int32_t mean = -1;

    size_t received = 0;
    while (received < sizeof(block)) {
        uint32_t length = 0;
        ESP_ERROR_CHECK(adc_continuous_read(adc, (uint8_t *)block + received,
                                            sizeof(block) - received, &length, portMAX_DELAY));
        received += length;
    }
    if (mean < 0) {
        mean = block[0].type1.data << DC_SHIFT;
        for (int i = 0; i < FILTER_TAPS - 1; ++i) {
            input[i] = block[0].type1.data;
        }
    }
    for (int i = 0; i < ADC_BLOCK_SAMPLES; ++i) {
        // The ESP32 I2S receiver swaps each pair of 16-bit mono samples.
        input[FILTER_TAPS - 1 + i] = block[i ^ 1].type1.data;
    }
    for (int i = 0; i < AUDIO_FRAME_SAMPLES; ++i) {
        // Half-band filter before the rate changes from 32 to 16 kHz. Its gain is 32.
        const int32_t *x = &input[2 * i];
        int32_t sum = -x[0] + 9 * x[2] + 16 * x[3] + 9 * x[4] - x[6];
        int32_t value = sum - (mean >> (DC_SHIFT - 5));
        mean += (sum - (mean >> (DC_SHIFT - 5))) >> 5;
        value /= 2; // 12-bit codes become 16-bit samples.
        frame[i] = value > INT16_MAX ? INT16_MAX : value < INT16_MIN ? INT16_MIN : value;
    }
    memmove(input, input + ADC_BLOCK_SAMPLES, (FILTER_TAPS - 1) * sizeof(input[0]));
}
