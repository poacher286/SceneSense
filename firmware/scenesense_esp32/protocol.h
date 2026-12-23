#pragma once

#include <Arduino.h>

// Newline-delimited JSON protocol (docs/hardware/PROTOCOL.md). Each call
// writes exactly one response line to Serial.
namespace protocol {

void handleLine(const char *line, size_t len);
void lineOverflow();  // over-long line: nack invalid_json, resync at next \n

}  // namespace protocol