// SceneSense ESP32 diffuser firmware (issue #20).
// Wire contract: docs/hardware/PROTOCOL.md (binding) as pinned by the merged
// host (app/device/). Arduino framework, ArduinoJson 6.x — see firmware/README.md.

#include "config.h"
#include "controller.h"
#include "protocol.h"

static char lineBuf[MAX_LINE_LEN];
static size_t lineLen = 0;
static bool lineOverflowed = false;
static unsigned long lastLedMs = 0;
static bool ledOn = false;

static void updateLed();

void setup() {
  Serial.begin(BAUD_RATE);
  controller::begin();
  Serial.print(F("[scenesense] firmware " FW_VERSION " ready\n"));
}

void loop() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n') {
      if (lineOverflowed) {
        // over-long line: ONE nack for the whole line (PROTOCOL.md "one
        // response per command") — the discarded tail is not re-parsed.
        lineOverflowed = false;
        lineLen = 0;
        protocol::lineOverflow();
      } else {
        if (lineLen > 0 && lineBuf[lineLen - 1] == '\r') {
          lineLen--;  // tolerate \r\n from serial monitors
        }
        if (lineLen > 0) {
          protocol::handleLine(lineBuf, lineLen);
        }
        lineLen = 0;
      }
    } else if (!lineOverflowed && lineLen < MAX_LINE_LEN - 1) {
      lineBuf[lineLen++] = c;
    } else {
      lineOverflowed = true;  // discard until the newline; nack there, once
      lineLen = 0;
    }
  }
  controller::tick();
  updateLed();
}

// LED (ESP32.md, simplified): solid = ready, ~4 Hz blink = diffusing.
static void updateLed() {
  unsigned long now = millis();
  if (!controller::running()) {
    digitalWrite(PIN_STATUS_LED, HIGH);
    ledOn = false;
    lastLedMs = now;
    return;
  }
  if (now - lastLedMs >= 125) {
    ledOn = !ledOn;
    digitalWrite(PIN_STATUS_LED, ledOn ? HIGH : LOW);
    lastLedMs = now;
  }
}