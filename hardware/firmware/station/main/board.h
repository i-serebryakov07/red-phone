// The pins of the station. The reference is the GPIO map in hardware/station/build.md.
#pragma once

#include "driver/gpio.h"

// Line bridge L298N
#define PIN_ENA GPIO_NUM_27
#define PIN_IN1 GPIO_NUM_26
#define PIN_IN2 GPIO_NUM_33
#define PIN_HOOK GPIO_NUM_34 // Low means that loop current flows.

// Panel
#define PIN_SDA GPIO_NUM_21
#define PIN_SCL GPIO_NUM_22
#define PIN_BUTTON GPIO_NUM_23 // Low means pressed.
#define PIN_KNOB_CLK GPIO_NUM_18
#define PIN_KNOB_DT GPIO_NUM_19
// The switch of the knob is on GPIO 4. It has no function yet.

// The drivers select the sound pins by channel:
// DAC_CHAN_0 is GPIO 25, to the phone.
// ADC_CHANNEL_0 of ADC_UNIT_1 is GPIO 36, from the phone. ADC 1 works with the radio on.
