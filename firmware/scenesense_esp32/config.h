#pragma once

#include <stdint.h>  // uint8_t: keep this header self-sufficient (M-3)

// SceneSense ESP32 firmware constants (issue #20).
// Binding contract: docs/hardware/PROTOCOL.md + the merged host wire layer
// (app/device/protocol.py, PR #37). tests/unit/device/test_firmware_protocol_parity.py
// pins the tables below to the host constants.

#define FW_VERSION "1.0.0"
#define PROTOCOL_VERSION "1.0"

#define BAUD_RATE 115200

// Longest serial line accepted; longer lines are rejected (invalid_json).
#define MAX_LINE_LEN 512

// Maximum continuous diffusion (docs/hardware/ESP32.md, "Maximum Runtime").
#define MAX_DURATION_S 10

// Pin assignments (docs/hardware/ESP32.md). ESP32.md documents four valves for
// five cartridges; cold_mint gets GPIO5 (not a strapping/flash pin) — a
// judgment call to verify against the actual board before first flash.
// GPIO2 (status LED) is likewise the doc's choice; verify on the board.
#define PIN_VALVE_PINE 18
#define PIN_VALVE_SEA_BREEZE 19
#define PIN_VALVE_PETRIHOR 21
#define PIN_VALVE_SMOKE 22
#define PIN_VALVE_COLD_MINT 5
#define PIN_FAN_PWM 23
#define PIN_STATUS_LED 2

// LEDC fan PWM: 5 kHz, 8-bit resolution (duty 0-255).
#define FAN_PWM_FREQ_HZ 5000
#define FAN_PWM_RES_BITS 8

// Stable error codes (docs/hardware/PROTOCOL.md). Do not extend.
#define ERR_INVALID_JSON "invalid_json"
#define ERR_INVALID_COMMAND "invalid_command"
#define ERR_INVALID_PAYLOAD "invalid_payload"
#define ERR_INVALID_CARTRIDGE "invalid_cartridge"
#define ERR_INVALID_DURATION "invalid_duration"
#define ERR_INVALID_INTENSITY "invalid_intensity"
#define ERR_BUSY "busy"
#define ERR_TIMEOUT "timeout"
#define ERR_INTERNAL_ERROR "internal_error"

// Single source of truth: names and valve pins share one index order.
static const char *const CARTRIDGE_NAMES[] = {
    "pine", "cold_mint", "petrichor", "sea_breeze", "smoke"};
static const uint8_t CARTRIDGE_VALVE_PINS[] = {PIN_VALVE_PINE,
                                               PIN_VALVE_COLD_MINT,
                                               PIN_VALVE_PETRIHOR,
                                               PIN_VALVE_SEA_BREEZE,
                                               PIN_VALVE_SMOKE};
static const int CARTRIDGE_COUNT = 5;