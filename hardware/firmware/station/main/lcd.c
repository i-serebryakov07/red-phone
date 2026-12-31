#include "lcd.h"

#include <string.h>

#include "board.h"
#include "driver/i2c_master.h"
#include "esp_check.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define I2C_HZ 100000
#define I2C_TIMEOUT_MS 50

// The PCF8574 pins of the display adapter. The upper four bits carry the data.
#define LCD_RS 0x01
#define LCD_E 0x04
#define LCD_LIGHT 0x08

static i2c_master_bus_handle_t bus;
static i2c_master_dev_handle_t lcd; // NULL without a display
static const lcd_glyphs_t *shown_glyphs;
static uint8_t light_bit = LCD_LIGHT;
static char shown[LCD_ROWS][LCD_COLUMNS + 1];

void lcd_init(void)
{
    const i2c_master_bus_config_t config = {
        .i2c_port = -1,
        .sda_io_num = PIN_SDA,
        .scl_io_num = PIN_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
    };
    ESP_ERROR_CHECK(i2c_new_master_bus(&config, &bus));
}

static size_t add_nibble(uint8_t *out, uint8_t bits, uint8_t rs)
{
    uint8_t value = (bits & 0xF0) | rs | light_bit;
    out[0] = value;
    out[1] = value | LCD_E;
    out[2] = value;
    return 3;
}

static size_t add_byte(uint8_t *out, uint8_t value, uint8_t rs)
{
    size_t used = add_nibble(out, value, rs);
    return used + add_nibble(out + used, value << 4, rs);
}

static esp_err_t send(const uint8_t *data, size_t length)
{
    return i2c_master_transmit(lcd, data, length, I2C_TIMEOUT_MS);
}

// This also works on a display that is already on. It does not clear the text.
static esp_err_t setup(void)
{
    uint8_t data[24];
    for (int i = 0; i < 3; ++i) {
        esp_err_t err = send(data, add_nibble(data, 0x30, 0));
        if (err != ESP_OK) {
            return err;
        }
        vTaskDelay(pdMS_TO_TICKS(5));
    }
    size_t used = add_nibble(data, 0x20, 0); // 4-bit mode
    used += add_byte(data + used, 0x28, 0);  // Two rows
    used += add_byte(data + used, 0x0C, 0);  // Display on, no cursor
    used += add_byte(data + used, 0x06, 0);  // Write from left to right
    return send(data, used);
}

static esp_err_t write_glyphs(const lcd_glyphs_t *glyphs)
{
    uint8_t data[6 * (LCD_GLYPH_ROWS + 1)];
    esp_err_t err = ESP_OK;
    for (int i = 0; i < LCD_GLYPHS && err == ESP_OK; ++i) {
        size_t used = add_byte(data, 0x40 | i * LCD_GLYPH_ROWS, 0);
        for (int row = 0; row < LCD_GLYPH_ROWS; ++row) {
            used += add_byte(data + used, (*glyphs)[i][row], LCD_RS);
        }
        err = send(data, used);
    }
    return err;
}

static esp_err_t set_light(bool on)
{
    uint8_t bit = on ? LCD_LIGHT : 0;
    if (bit == light_bit) {
        return ESP_OK;
    }
    light_bit = bit;
    return send(&bit, 1);
}

static esp_err_t write_row(int row, const char *text)
{
    uint8_t data[6 * (LCD_COLUMNS + 1)];
    size_t used = add_byte(data, 0x80 | (row ? 0x40 : 0), 0);
    for (int i = 0; i < LCD_COLUMNS; ++i) {
        used += add_byte(data + used, text[i], LCD_RS);
    }
    return send(data, used);
}

bool lcd_find(void)
{
    if (lcd) {
        return false;
    }
    if (!gpio_get_level(PIN_SDA) && !gpio_get_level(PIN_SCL)) {
        return false; // The power switch is off, so the pull-ups have no supply.
    }
    static const uint16_t addresses[] = {0x27, 0x3F};
    for (int i = 0; i < 2; ++i) {
        if (i2c_master_probe(bus, addresses[i], I2C_TIMEOUT_MS) != ESP_OK) {
            continue;
        }
        const i2c_device_config_t config = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = addresses[i],
            .scl_speed_hz = I2C_HZ,
        };
        if (i2c_master_bus_add_device(bus, &config, &lcd) != ESP_OK) {
            lcd = NULL;
            return false;
        }
        vTaskDelay(pdMS_TO_TICKS(50)); // The display controller starts slowly.
        return true;
    }
    i2c_master_bus_reset(bus); // An interrupted transfer can hold SDA low.
    return false;
}

void lcd_draw(const lcd_glyphs_t *glyphs, const char rows[LCD_ROWS][LCD_COLUMNS + 1], bool light, bool refresh)
{
    if (!lcd) {
        return;
    }
    esp_err_t err = set_light(light);
    if (refresh && err == ESP_OK) {
        err = setup();
    }
    if ((refresh || glyphs != shown_glyphs) && err == ESP_OK) {
        err = write_glyphs(glyphs);
        shown_glyphs = glyphs;
    }
    for (int row = 0; row < LCD_ROWS && err == ESP_OK; ++row) {
        if (refresh || memcmp(rows[row], shown[row], LCD_COLUMNS)) {
            err = write_row(row, rows[row]);
            memcpy(shown[row], rows[row], LCD_COLUMNS);
        }
    }
    if (err != ESP_OK) {
        i2c_master_bus_rm_device(lcd);
        lcd = NULL;
    }
}
