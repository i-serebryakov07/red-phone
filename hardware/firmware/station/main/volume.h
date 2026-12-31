// The volume of the sound from the Bridge. The rotary encoder sets it.
#pragma once

#include <stdbool.h>

#define VOLUME_MAX 10

// Call this after nvs_flash_init. It loads the last level.
void volume_init(void);
// Read the encoder. Return true if the user turned it, also at the end of the range.
// Only the panel task calls this.
bool volume_poll(void);
// 1 to VOLUME_MAX. The sound is never off, so the phone does not seem defective.
int volume_level(void);
