// Bytes on UART0, which the DevKit connects to USB.
#pragma once

#include <stddef.h>
#include <stdint.h>

void usb_init(void);
// Wait up to 10 ms for the first byte.
size_t usb_read(uint8_t *data, size_t size);
void usb_write(const uint8_t *data, size_t length);
