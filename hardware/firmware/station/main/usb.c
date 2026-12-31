#include "usb.h"

#include "driver/uart.h"
#include "esp_check.h"

#define PORT UART_NUM_0
#define BAUD 921600
#define WAIT_MS 10

void usb_init(void)
{
    const uart_config_t config = {
        .baud_rate = BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_driver_install(PORT, 16384, 8192, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(PORT, &config));
}

size_t usb_read(uint8_t *data, size_t size)
{
    size_t waiting = 0;
    uart_get_buffered_data_len(PORT, &waiting);
    size_t wanted = waiting == 0 ? 1 : waiting < size ? waiting : size;
    int received = uart_read_bytes(PORT, data, wanted, pdMS_TO_TICKS(WAIT_MS));
    return received > 0 ? received : 0;
}

void usb_write(const uint8_t *data, size_t length)
{
    uart_write_bytes(PORT, data, length);
}
