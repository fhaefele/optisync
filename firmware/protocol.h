#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

enum { RED=1, IR=2, BOTH=3, STAGGER=4 };
enum { NORMAL, DARK, ALL, CHECKER, SINGLE, AUTO_CAL };
enum { TIMECODE, SWEEP, PPS, PERIODIC, COUNTER_V1, OFF };
typedef struct {
    uint32_t period_us;
    uint8_t profile, bank, board, gain, mode, led, output[2], invert, autostart;
} settings_t;

extern const uint16_t slot_us[5];
uint16_t crc16(const void *data, size_t len);
void packet(uint8_t buf[16], uint64_t run, uint32_t sequence, uint8_t profile, bool legacy);
uint32_t pattern(const settings_t *cfg, uint32_t tick, bool half, uint16_t words[5]);
void markers(const settings_t *cfg, uint64_t run, uint32_t epoch, uint32_t out[64]);
