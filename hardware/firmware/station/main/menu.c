#include "menu.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#define SECOND_US 1000000LL
#define HOME_US (15 * SECOND_US)   // Leave the menu after this time without a press.
#define SAVER_US (60 * SECOND_US)  // Start the screensaver.
#define DARK_US (360 * SECOND_US)  // Turn the display off.
#define VOLUME_US (2 * SECOND_US)
#define STEP_MIN_US 550000 // One step of the screensaver
#define STEP_MAX_US 800000
#define RUN_STEP_US 300000 // One step of the figure during a wait
#define FIGURE 3           // Characters
#define LAST_PLACE (LCD_COLUMNS - FIGURE)
#define WALK_STEPS 40 // After these steps, the figure goes directly to the edge.
#define MEET_WALK 7
#define MEET_TALK 8

// A short press goes from HOME to INFO and back to HOME.
typedef enum { HOME, BLUETOOTH, RING_TEST, PAIRED, INFO, FORGET, INFO_LINE, INFO_ERRORS, INFO_TIME } page_t;

// A figure is 15 x 8 dots, or three characters. The legs move between two frames.
// The first five characters of each walking set are the same parts: left, middle and right of the
// first frame, then left and right of the second frame.
enum { LEFT, MIDDLE, RIGHT, LEFT_2, RIGHT_2, EXTRA };

static const lcd_glyphs_t claude = {
    {0x07, 0x06, 0x06, 0x1F, 0x1F, 0x07, 0x05, 0x05},
    {0x1F, 0x1F, 0x1F, 0x1F, 0x1F, 0x1F, 0x00, 0x00},
    {0x1C, 0x0C, 0x0C, 0x1F, 0x1F, 0x1C, 0x14, 0x14},
    {0x07, 0x06, 0x06, 0x1F, 0x1F, 0x07, 0x0A, 0x0A},
    {0x1C, 0x0C, 0x0C, 0x1F, 0x1F, 0x1C, 0x0A, 0x0A},
    {0x1D, 0x0D, 0x0F, 0x1E, 0x1C, 0x1C, 0x14, 0x14}, // Right, with the arm up
    {0x07, 0x07, 0x06, 0x1F, 0x1F, 0x07, 0x05, 0x05}, // Left, asleep
    {0x1C, 0x1C, 0x0C, 0x1F, 0x1F, 0x1C, 0x14, 0x14}, // Right, asleep
};
enum { ARM_UP = EXTRA, SLEEP_LEFT, SLEEP_RIGHT };

static const lcd_glyphs_t claude_with_hat = {
    {0x00, 0x00, 0x0F, 0x06, 0x1F, 0x07, 0x05, 0x05},
    {0x0E, 0x0E, 0x1F, 0x1F, 0x1F, 0x1F, 0x00, 0x00},
    {0x00, 0x00, 0x1E, 0x0C, 0x1F, 0x1C, 0x14, 0x14},
    {0x00, 0x00, 0x0F, 0x06, 0x1F, 0x07, 0x0A, 0x0A},
    {0x00, 0x00, 0x1E, 0x0C, 0x1F, 0x1C, 0x0A, 0x0A},
};

// A terminal with a prompt
static const lcd_glyphs_t codex = {
    {0x0F, 0x14, 0x12, 0x14, 0x10, 0x0F, 0x04, 0x04},
    {0x1F, 0x00, 0x00, 0x1C, 0x00, 0x1F, 0x00, 0x00},
    {0x1E, 0x01, 0x01, 0x01, 0x01, 0x1E, 0x04, 0x04},
    {0x0F, 0x14, 0x12, 0x14, 0x10, 0x0F, 0x02, 0x02},
    {0x1E, 0x01, 0x01, 0x01, 0x01, 0x1E, 0x08, 0x08},
    {0x1F, 0x00, 0x00, 0x00, 0x00, 0x1F, 0x00, 0x00}, // Middle, without the cursor
};
enum { NO_CURSOR = EXTRA };

static const lcd_glyphs_t meeting = {
    {0x07, 0x06, 0x06, 0x1F, 0x1F, 0x07, 0x05, 0x05},
    {0x1F, 0x1F, 0x1F, 0x1F, 0x1F, 0x1F, 0x00, 0x00},
    {0x1C, 0x0C, 0x0C, 0x1F, 0x1F, 0x1C, 0x14, 0x14},
    {0x1D, 0x0D, 0x0F, 0x1E, 0x1C, 0x1C, 0x14, 0x14},
    {0x0F, 0x14, 0x12, 0x14, 0x10, 0x0F, 0x04, 0x04},
    {0x1F, 0x00, 0x00, 0x1C, 0x00, 0x1F, 0x00, 0x00},
    {0x1E, 0x01, 0x01, 0x01, 0x01, 0x1E, 0x04, 0x04},
    {0x00, 0x0A, 0x1F, 0x1F, 0x0E, 0x04, 0x00, 0x00},
};
enum { MEET_ARM_UP = 3, MEET_CODEX, HEART = 7 };

typedef enum { WALK, STAND, WAVE, SLEEP, MEET } act_t;

static struct {
    bool on;
    uint32_t random;
    int64_t next_us; // The next step
    const lcd_glyphs_t *glyphs;
    act_t act;
    int act_steps; // The rest of a stop
    int step;      // In this scene
    int row;
    int column; // Can be outside of the display
    int direction;
} saver;

static page_t page;
static int64_t press_us;  // The last press or automatic page change
static int64_t active_us; // The last event that keeps the display on
static int64_t talk_us;   // The start of the call
static int64_t volume_end_us;
static char digits[LCD_COLUMNS]; // The dialed number

static void add_digit(char key)
{
    size_t used = strlen(digits);
    if (key == '*' || key == '#') {
        digits[0] = 0; // These keys cancel the number.
    } else if (used < sizeof(digits) - 1) {
        digits[used] = key;
        digits[used + 1] = 0;
    }
}

static bool has_text(const menu_input_t *input)
{
    return input->link != LINK_NONE && input->text.rows[0][0];
}

static void go_home(int64_t now)
{
    page = HOME;
    press_us = now;
}

static void follow_phone(const menu_input_t *input)
{
    static call_phase_t last_phase;
    static uint8_t last_count;
    static bool was_refused;
    static link_screen_t last_text;
    int64_t now = input->now_us;
    if (input->phase != last_phase) {
        last_phase = input->phase;
        active_us = now;
        if (input->phase == CALL_DIAL) {
            digits[0] = 0;
        } else if (input->phase == CALL_TALK) {
            talk_us = now;
        }
        if (input->phase != CALL_IDLE && input->phase != CALL_RING_TEST) {
            go_home(now);
        }
    }
    if (input->key_count != last_count) {
        last_count = input->key_count;
        if (input->phase == CALL_DIAL) {
            add_digit(input->key);
        }
    }
    if (memcmp(&input->text, &last_text, sizeof(last_text))) {
        last_text = input->text;
        digits[0] = 0; // The Bridge has the number.
    }
    bool refused = input->bluetooth == BLE_REFUSED;
    if (refused && !was_refused && page != FORGET) {
        go_home(now);
    }
    was_refused = refused;
    if (input->volume_turned) {
        volume_end_us = now + VOLUME_US;
    }
    if (input->phase != CALL_IDLE || refused || input->bluetooth == BLE_CODE || input->volume_turned) {
        active_us = now;
    }
    if (page != HOME && now - press_us >= HOME_US) {
        go_home(now);
    }
}

static int roll(int sides)
{
    saver.random ^= saver.random << 13;
    saver.random ^= saver.random >> 17;
    saver.random ^= saver.random << 5;
    return saver.random % sides;
}

// Each scene starts and ends with an empty display, so nobody sees the change of the glyphs.
static void start_scene(void)
{
    static const lcd_glyphs_t *const figures[] = {&claude, &claude, &claude_with_hat, &codex};
    saver.step = 0;
    saver.row = roll(LCD_ROWS);
    saver.act = roll(5) ? WALK : MEET;
    saver.glyphs = saver.act == MEET ? &meeting : figures[roll(4)];
    saver.direction = roll(2) ? 1 : -1;
    saver.column = saver.direction > 0 ? -FIGURE : LCD_COLUMNS;
}

static void stop_for(act_t act, int steps)
{
    saver.act = act;
    saver.act_steps = steps;
}

static void step_scene(void)
{
    ++saver.step;
    if (saver.act == MEET) {
        if (saver.step > 2 * MEET_WALK + MEET_TALK) {
            start_scene();
        }
        return;
    }
    if (saver.act != WALK) {
        if (--saver.act_steps == 0) {
            saver.act = WALK;
        }
        return;
    }
    bool is_claude = saver.glyphs == &claude;
    if (saver.column >= 0 && saver.column <= LAST_PLACE && saver.step < WALK_STEPS) {
        switch (roll(14)) {
        case 0:
            saver.direction = -saver.direction;
            break;
        case 1:
            saver.row = !saver.row;
            return;
        case 2:
            stop_for(is_claude ? WAVE : STAND, 4 + roll(3));
            return;
        case 3:
            stop_for(is_claude ? SLEEP : STAND, is_claude ? 8 + roll(6) : 4);
            return;
        }
    }
    saver.column += saver.direction;
    if (saver.column < -FIGURE || saver.column > LCD_COLUMNS) {
        start_scene();
    }
}

static void follow_saver(const menu_input_t *input)
{
    int64_t idle_us = input->now_us - active_us;
    bool on = idle_us >= SAVER_US && idle_us < DARK_US;
    if (on && !saver.on) {
        saver.random = input->seed | 1; // It must not be 0.
        start_scene();
    } else if (on && input->now_us >= saver.next_us) {
        step_scene();
    } else {
        saver.on = on;
        return;
    }
    saver.on = true;
    saver.next_us = input->now_us + STEP_MIN_US + roll(STEP_MAX_US - STEP_MIN_US);
}

static page_t next_page(void)
{
    switch (page) {
    case INFO:
        return HOME;
    case FORGET:
        return PAIRED;
    case INFO_TIME:
        return INFO_LINE;
    default:
        return page + 1;
    }
}

static menu_action_t hold(const menu_input_t *input)
{
    if (page == INFO) {
        page = INFO_LINE;
        return MENU_NONE;
    }
    if (page >= INFO_LINE) {
        page = INFO;
        return MENU_NONE;
    }
    if (input->handset_up) {
        return MENU_NONE; // A flash write stops the sound, and the radio can carry the call.
    }
    switch (page) {
    case HOME:
        if (input->bluetooth == BLE_REFUSED) {
            page = FORGET;
        }
        return MENU_NONE;
    case BLUETOOTH:
        return MENU_BLUETOOTH;
    case RING_TEST:
        return MENU_RING_TEST;
    case PAIRED:
        if (input->paired) {
            page = FORGET;
        }
        return MENU_NONE;
    case FORGET:
        page = PAIRED;
        return MENU_FORGET_MAC;
    default:
        return MENU_NONE;
    }
}

menu_action_t menu_update(const menu_input_t *input, press_t press)
{
    follow_phone(input);
    follow_saver(input);
    if (press == PRESS_NONE) {
        return MENU_NONE;
    }
    bool asleep = input->now_us - active_us >= SAVER_US;
    press_us = active_us = input->now_us;
    if (asleep || input->bluetooth == BLE_CODE) {
        return MENU_NONE; // The first press only wakes the display.
    }
    if (input->phase == CALL_RING || input->phase == CALL_RING_TEST) {
        return MENU_SILENCE;
    }
    if (press == PRESS_LONG) {
        return hold(input);
    }
    page = next_page();
    return MENU_NONE;
}

static const char *link_name(link_type_t link)
{
    return link == LINK_USB ? "USB" : link == LINK_BLE ? "BT" : "No Mac";
}

static unsigned small(uint32_t count)
{
    return count > 999 ? 999 : count;
}

static void render_no_mac(const menu_input_t *input, char text[LCD_ROWS][40])
{
    if (input->bluetooth_on) {
        strcpy(text[0], "Mac not found");
        strcpy(text[1], "Start RedPhone");
    } else {
        strcpy(text[0], "Bluetooth is off");
        strcpy(text[1], "Connect USB");
    }
}

// Put characters into a row that has 16 characters. Ignore the part outside of the display.
static void put(char *row, int column, const char *characters, int count)
{
    for (int i = 0; i < count; ++i) {
        if (column + i >= 0 && column + i < LCD_COLUMNS) {
            row[column + i] = characters[i];
        }
    }
}

static void put_figure(char *row, int column, int left, int middle, int right)
{
    const char figure[FIGURE] = {LCD_GLYPH(left), LCD_GLYPH(middle), LCD_GLYPH(right)};
    put(row, column, figure, FIGURE);
}

static void put_walk(char *row, int column, unsigned step)
{
    put_figure(row, column, step % 2 ? LEFT_2 : LEFT, MIDDLE, step % 2 ? RIGHT_2 : RIGHT);
}

static void clear(char text[LCD_ROWS][40])
{
    for (int row = 0; row < LCD_ROWS; ++row) {
        memset(text[row], ' ', LCD_COLUMNS);
        text[row][LCD_COLUMNS] = 0;
    }
}

static void render_text(const menu_input_t *input, char text[LCD_ROWS][40])
{
    clear(text);
    for (int row = 0; row < LCD_ROWS; ++row) {
        for (int i = 0; i < LCD_COLUMNS; ++i) {
            char character = input->text.rows[row][i];
            text[row][i] = character >= ' ' && character <= '~' ? character : ' ';
        }
    }
    if (input->text.waits) {
        unsigned step = input->now_us / RUN_STEP_US % (2 * LAST_PLACE);
        memset(text[1], ' ', LCD_COLUMNS);
        put_walk(text[1], step <= LAST_PLACE ? step : 2 * LAST_PLACE - step, step);
    }
}

static void render_home(const menu_input_t *input, char text[LCD_ROWS][40])
{
    unsigned seconds = (input->now_us - talk_us) / SECOND_US;
    char time[16];
    bool in_call = input->phase == CALL_RING || input->phase == CALL_SILENCED || input->phase == CALL_DIAL ||
                   input->phase == CALL_TALK;
    if (in_call && has_text(input) && !(input->phase == CALL_DIAL && digits[0])) {
        render_text(input, text);
        return;
    }
    switch (input->phase) {
    case CALL_RING:
        strcpy(text[0], "Incoming call");
        strcpy(text[1], "Tap: silence");
        break;
    case CALL_SILENCED:
        strcpy(text[0], "Incoming call");
        strcpy(text[1], "Pick up to hear");
        break;
    case CALL_DIAL:
        strcpy(text[0], "Dial a number");
        sprintf(text[1], "%s_", digits);
        break;
    case CALL_TALK:
        snprintf(time, sizeof(time), "%02u:%02u", seconds / 60, seconds % 60);
        sprintf(text[0], "On call%9s", time);
        sprintf(text[1], "Key: %c%10s", input->key ? input->key : '-', link_name(input->link));
        break;
    default:
        if (input->link == LINK_NONE) {
            render_no_mac(input, text);
        } else {
            sprintf(text[0], "Ready%11s", link_name(input->link));
            strcpy(text[1], "Pick up to dial");
        }
    }
}

static void render_page(const menu_input_t *input, char text[LCD_ROWS][40])
{
    const char *hint = "";
    uint32_t seconds = input->now_us / SECOND_US;
    switch (page) {
    case HOME:
        render_home(input, text);
        return;
    case BLUETOOTH:
        sprintf(text[0], "Bluetooth    %3s", input->bluetooth_on ? "ON" : "OFF");
        hint = input->bluetooth_on ? "Hold: turn off" : "Hold: turn on";
        break;
    case RING_TEST:
        strcpy(text[0], "Ring test");
        hint = "Hold: ring 5 s";
        break;
    case PAIRED:
        sprintf(text[0], "Paired Mac   %3s", input->paired ? "YES" : "NO");
        hint = input->paired ? "Hold: forget" : "Start RedPhone";
        break;
    case FORGET:
        strcpy(text[0], "Forget the Mac?");
        hint = "Hold=yes  Tap=no";
        break;
    case INFO:
        strcpy(text[0], "System info");
        strcpy(text[1], "Hold: open");
        return;
    case INFO_LINE:
        if (input->line == LINE_OFF) {
            strcpy(text[0], "Line off");
        } else {
            sprintf(text[0], "%s  phone %s", input->line == LINE_RING ? "Ring" : "Feed",
                    input->handset_up ? "up" : "down");
        }
        sprintf(text[1], "%-10skey: %c", link_name(input->link), input->key ? input->key : '-');
        return;
    case INFO_ERRORS:
        sprintf(text[0], "Lost %3u Bad %3u", small(input->lost_packets), small(input->bad_packets));
        sprintf(text[1], "Gaps %3u ADC %3u", small(input->underruns), small(input->lost_adc_blocks));
        return;
    case INFO_TIME:
        sprintf(text[0], "Up %" PRIu32 ":%02u:%02u", seconds / 3600, (unsigned)(seconds / 60 % 60),
                (unsigned)(seconds % 60));
        snprintf(text[1], sizeof(text[1]), "Start: %s", input->start_cause);
        return;
    }
    strcpy(text[1], input->handset_up ? "Hang up first" : hint);
}

static void render_meeting(char *row)
{
    int step = saver.step;
    int way = step < MEET_WALK ? step : step < MEET_WALK + MEET_TALK ? MEET_WALK : 2 * MEET_WALK + MEET_TALK - step;
    int talk = step - MEET_WALK; // Two hearts appear one after the other.
    bool talks = talk >= 0 && talk < MEET_TALK;
    put_figure(row, way - FIGURE, LEFT, MIDDLE, talks && talk % 2 ? MEET_ARM_UP : RIGHT);
    put_figure(row, LCD_COLUMNS - way, MEET_CODEX, MEET_CODEX + 1, MEET_CODEX + 2);
    const char hearts[] = {LCD_GLYPH(HEART), LCD_GLYPH(HEART)};
    if (talks && talk >= 2) {
        put(row, way, hearts, talk == 2 ? 1 : 2);
    }
}

static void render_saver(char text[LCD_ROWS][40])
{
    clear(text);
    char *row = text[saver.row];
    bool odd = saver.step % 2;
    int snores;
    switch (saver.act) {
    case WALK:
        put_walk(row, saver.column, saver.step);
        break;
    case STAND:
        put_figure(row, saver.column, LEFT, saver.glyphs == &codex && odd ? NO_CURSOR : MIDDLE, RIGHT);
        break;
    case WAVE:
        put_figure(row, saver.column, LEFT, MIDDLE, odd ? ARM_UP : RIGHT);
        break;
    case SLEEP:
        snores = 1 + saver.step % 3;
        put_figure(row, saver.column, SLEEP_LEFT, MIDDLE, SLEEP_RIGHT);
        put(row, saver.column < LAST_PLACE - 3 ? saver.column + FIGURE : saver.column - 3, "zZz", snores);
        break;
    case MEET:
        render_meeting(row);
        break;
    }
}

void menu_render(const menu_input_t *input, menu_screen_t *screen)
{
    char text[LCD_ROWS][40] = {"", ""};
    int64_t idle_us = input->now_us - active_us;
    screen->light = idle_us < DARK_US;
    screen->glyphs = idle_us >= SAVER_US && saver.on ? saver.glyphs
                     : input->text.agent == AGENT_CODEX ? &codex : &claude;
    if (input->bluetooth == BLE_CODE) {
        strcpy(text[0], "Code for the Mac");
        sprintf(text[1], "%06u", input->code);
    } else if (input->now_us < volume_end_us) {
        sprintf(text[0], "Volume %d", input->volume);
        memset(text[1], 0xFF, input->volume); // A full block on the display
    } else if (input->phase == CALL_RING_TEST) {
        strcpy(text[0], "Ring test");
        strcpy(text[1], "Tap: stop");
    } else if (page == HOME && input->phase == CALL_IDLE && input->bluetooth == BLE_REFUSED) {
        strcpy(text[0], "New Mac found");
        strcpy(text[1], "Hold: replace");
    } else if (idle_us < SAVER_US) {
        render_page(input, text);
    } else if (screen->light) {
        render_saver(text);
    }
    for (int row = 0; row < LCD_ROWS; ++row) {
        snprintf(screen->rows[row], sizeof(screen->rows[row]), "%-16.16s", text[row]);
    }
}
