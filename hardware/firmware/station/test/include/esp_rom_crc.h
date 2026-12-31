// The Mac build uses zlib in place of the ESP32 ROM.
#pragma once

#include <zlib.h>

#define esp_rom_crc32_le(crc, data, length) crc32(crc, data, length)
