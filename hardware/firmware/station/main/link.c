#include "link.h"

#include <string.h>

#include "adpcm.h"
#include "ble.h"
#include "esp_check.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "packet.h"
#include "usb.h"

enum { PACKET_AUDIO = 1, PACKET_CONTROL = 2, PACKET_STATUS = 3, PACKET_ADPCM = 4, PACKET_SCREEN = 5 };

#define TIMEOUT_US 3000000
#define MIN_CONTROL 3 // The size of the older format

static link_handlers_t handlers;
static volatile link_type_t active;
static int64_t control_us; // The last control packet of the active connection
static packet_parser_t usb_parser = {.expected = -1};
static packet_parser_t ble_parser = {.expected = -1};
static uint32_t audio_packets;
static SemaphoreHandle_t send_lock;

static void handle_packet(uint8_t type, const uint8_t *payload, size_t length, void *arg)
{
    link_type_t source = arg == &usb_parser ? LINK_USB : LINK_BLE;
    if (type == PACKET_CONTROL && length >= MIN_CONTROL) {
        if (active == LINK_NONE) {
            active = source;
        }
        if (active == source) {
            link_control_t control = {0};
            memcpy(&control, payload, length < sizeof(control) ? length : sizeof(control));
            control_us = esp_timer_get_time();
            handlers.control(&control);
        }
        return;
    }
    if (active != source) {
        return;
    }
    if (type == PACKET_SCREEN) {
        if (length == sizeof(link_screen_t)) {
            handlers.screen((const link_screen_t *)payload);
        }
        return;
    }
    static int16_t samples[LINK_MAX_SAMPLES];
    size_t count = 0;
    if (type == PACKET_AUDIO) {
        memcpy(samples, payload, length);
        count = length / 2;
    } else if (type == PACKET_ADPCM) {
        count = adpcm_decode(payload, length, samples, LINK_MAX_SAMPLES);
    }
    if (count) {
        ++audio_packets;
        handlers.audio(samples, count);
    }
}

void link_init(const link_handlers_t *new_handlers)
{
    _Static_assert(PACKET_MAX_PAYLOAD <= sizeof(int16_t[LINK_MAX_SAMPLES]), "A sound packet must fit");
    handlers = *new_handlers;
    send_lock = xSemaphoreCreateMutex();
    configASSERT(send_lock);
    usb_init();
    ble_init();
}

void link_poll(void)
{
    static uint8_t data[1024];
    size_t length = usb_read(data, sizeof(data)); // This waits.
    packet_feed(&usb_parser, data, length, handle_packet, &usb_parser);

    static unsigned connection;
    unsigned now_connection = ble_connection();
    if (now_connection != connection) {
        connection = now_connection;
        packet_restart(&ble_parser);
        if (active == LINK_BLE) {
            active = LINK_NONE;
        }
    }
    while ((length = ble_read(data, sizeof(data)))) {
        packet_feed(&ble_parser, data, length, handle_packet, &ble_parser);
    }
    if (active != LINK_NONE && esp_timer_get_time() - control_us > TIMEOUT_US) {
        active = LINK_NONE;
    }
}

link_type_t link_active(void)
{
    return active;
}

// The caller has the lock.
static void send(link_type_t target, uint8_t type, const void *payload, size_t length)
{
    static uint8_t packet[PACKET_MAX_SIZE];
    static uint8_t usb_sequence;
    static uint8_t ble_sequence;
    if (target == LINK_USB) {
        usb_write(packet, packet_pack(packet, type, usb_sequence++, payload, length));
    } else if (target == LINK_BLE) {
        // The Bridge sees a gap in the sequence if the radio drops the packet here.
        ble_write(packet, packet_pack(packet, type, ble_sequence++, payload, length));
    }
}

void link_send_status(const link_status_t *status)
{
    xSemaphoreTake(send_lock, portMAX_DELAY);
    send(LINK_USB, PACKET_STATUS, status, sizeof(*status));
    send(LINK_BLE, PACKET_STATUS, status, sizeof(*status));
    xSemaphoreGive(send_lock);
}

void link_send_audio(const int16_t *samples, size_t count)
{
    static uint8_t block[ADPCM_SIZE(LINK_MAX_SAMPLES)];
    static adpcm_t encoder;
    link_type_t target = active;
    xSemaphoreTake(send_lock, portMAX_DELAY);
    if (target == LINK_USB) {
        send(LINK_USB, PACKET_AUDIO, samples, count * sizeof(samples[0]));
    } else if (target == LINK_BLE) {
        adpcm_encode(&encoder, samples, count, block);
        send(LINK_BLE, PACKET_ADPCM, block, ADPCM_SIZE(count));
    }
    xSemaphoreGive(send_lock);
}

uint32_t link_audio_packets(void)
{
    return audio_packets;
}

uint32_t link_lost_packets(void)
{
    return usb_parser.lost + ble_parser.lost;
}

uint32_t link_bad_packets(void)
{
    return usb_parser.bad + ble_parser.bad;
}
