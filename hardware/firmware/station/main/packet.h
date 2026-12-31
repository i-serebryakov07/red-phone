// The packet format of the station protocol. See docs/protocol.md.
#pragma once

#include <stddef.h>
#include <stdint.h>

#define PACKET_MAX_PAYLOAD 1024
#define PACKET_OVERHEAD 10 // A5 5A, type, sequence, payload length, CRC-32
#define PACKET_MAX_SIZE (PACKET_MAX_PAYLOAD + PACKET_OVERHEAD)

typedef void (*packet_handler_t)(uint8_t type, const uint8_t *payload, size_t length, void *arg);

typedef struct {
    uint8_t buffer[2 * PACKET_MAX_SIZE];
    size_t used;
    int expected;  // The next sequence number, or -1
    uint32_t lost; // Gaps in the sequence numbers
    uint32_t bad;
} packet_parser_t;

// Forget the data of the last connection. Keep the counters.
void packet_restart(packet_parser_t *parser);
// Find valid packets in a byte stream. Skip damaged data.
void packet_feed(packet_parser_t *parser, const uint8_t *data, size_t length, packet_handler_t handler, void *arg);
// Return the size of the packet.
size_t packet_pack(uint8_t *out, uint8_t type, uint8_t sequence, const void *payload, size_t length);
