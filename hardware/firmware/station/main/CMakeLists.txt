idf_component_register(SRCS "main.c" "call.c" "line.c" "audio.c" "dtmf.c"
                            "link.c" "packet.c" "adpcm.c" "usb.c" "ble.c"
                            "panel.c" "menu.c" "lcd.c" "volume.c"
                       PRIV_REQUIRES bt esp_adc esp_driver_dac esp_driver_gpio esp_driver_gptimer
                                     esp_driver_i2c esp_driver_pcnt esp_driver_uart esp_rom esp_timer nvs_flash)
