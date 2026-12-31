// The phone line: feed, ring and hook detector.
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "call.h"

// Set ENA low first after each start.
void line_init(void);
void line_start(void);

// Request a mode. A repeated request has no effect. A pickup or a timeout ends
// the ring in the feed state, so only a new request starts another ring.
void line_request(line_mode_t mode);

line_mode_t line_mode(void);
bool line_handset_up(void);
