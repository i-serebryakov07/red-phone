// Bytes on Bluetooth Low Energy. One Mac can connect, and only after a pairing with a code.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum {
    BLE_NOT_PAIRED, // The first Mac can pair.
    BLE_WAITING,    // Only the paired Mac can connect.
    BLE_CODE,       // The display must show ble_code().
    BLE_REFUSED,    // Another Mac, or a Mac that lost the pairing, tried to pair.
    BLE_CONNECTED,
} ble_state_t;

void ble_init(void);
ble_state_t ble_state(void);
unsigned ble_code(void); // Six digits
bool ble_paired(void);
// Without Bluetooth no Mac can find the station. The setting stays after a restart.
// This writes to the flash, so do not call it during a call.
bool ble_enabled(void);
void ble_set_enabled(bool on);
// Remove the paired Mac.
void ble_forget(void);

// This number changes at each start and end of a connection.
unsigned ble_connection(void);
// Return 0 if no data waits.
size_t ble_read(uint8_t *data, size_t size);
// Drop the data if the connection is not ready or the radio is too slow.
void ble_write(const uint8_t *data, size_t length);
