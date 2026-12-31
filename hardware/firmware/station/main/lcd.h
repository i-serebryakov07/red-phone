// The LCD1602 display with a PCF8574 adapter.
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define LCD_COLUMNS 16
#define LCD_ROWS 2
#define LCD_GLYPHS 8
#define LCD_GLYPH_ROWS 8
#define LCD_GLYPH(index) (8 + (index)) // The character for one glyph. 0-7 also work, but 0 ends a string.

// The display keeps one set of glyphs as its own characters. The lower five bits of each row are the dots.
typedef uint8_t lcd_glyphs_t[LCD_GLYPHS][LCD_GLYPH_ROWS];

void lcd_init(void);
// Search for the display. Return true if it is new.
bool lcd_find(void);
// Write the changed glyphs and rows. The refresh repairs the display after a short loss of its supply.
// Without a display this does nothing.
void lcd_draw(const lcd_glyphs_t *glyphs, const char rows[LCD_ROWS][LCD_COLUMNS + 1], bool light, bool refresh);
