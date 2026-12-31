#include "packet.h"

#include <string.h>

#include "esp_rom_crc.h"

#define HEADER 6  // A5 5A, type, sequence, payload length (little-endian)
#define TRAILER 4 // CRC-32 of the type, sequence, length and payload

size_t packet_pack(uint8_t *out, uint8_t type, uint8_t sequence, const void *payload, size_t length)
{
    out[0] = 0xA5;
    out[1] = 0x5A;
    out[2] = type;
    out[3] = sequence;
    out[4] = length;
    out[5] = length >> 8;
    memcpy(out + HEADER, payload, length);
    uint32_t crc = esp_rom_crc32_le(0, out + 2, HEADER - 2 + length);
    memcpy(out + HEADER + length, &crc, TRAILER);
    return HEADER + length + TRAILER;
}

void packet_restart(packet_parser_t *parser)
{
    parser->used = 0;
    parser->expected = -1;
}

static void find_packets(packet_parser_t *parser, packet_handler_t handler, void *arg)
{
    size_t start = 0;
    while (parser->used - start >= HEADER + TRAILER) {
        const uint8_t *packet = parser->buffer + start;
        if (packet[0] != 0xA5 || packet[1] != 0x5A) {
            ++start;
            continue;
        }
        size_t length = packet[4] | packet[5] << 8;
        if (length > PACKET_MAX_PAYLOAD) {
            ++parser->bad;
            ++start;
            continue;
        }
        if (parser->used - start < HEADER + length + TRAILER) {
            break;
        }
        uint32_t crc;
        memcpy(&crc, packet + HEADER + length, TRAILER);
        if (crc != esp_rom_crc32_le(0, packet + 2, HEADER - 2 + length)) {
            ++parser->bad;
            ++start;
            continue;
        }
        if (parser->expected >= 0) {
            parser->lost += (uint8_t)(packet[3] - parser->expected);
        }
        parser->expected = (uint8_t)(packet[3] + 1);
        handler(packet[2], packet + HEADER, length, arg);
        start += HEADER + length + TRAILER;
    }
    parser->used -= start;
    memmove(parser->buffer, parser->buffer + start, parser->used);
}

void packet_feed(packet_parser_t *parser, const uint8_t *data, size_t length, packet_handler_t handler, void *arg)
{
    while (length) {
        // find_packets always leaves less than one packet, so there is space.
        size_t space = sizeof(parser->buffer) - parser->used;
        size_t part = length < space ? length : space;
        memcpy(parser->buffer + parser->used, data, part);
        parser->used += part;
        data += part;
        length -= part;
        find_packets(parser, handler, arg);
    }
}
