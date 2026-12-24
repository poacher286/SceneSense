// SceneSense ESP32 diffuser firmware (issue #20).
// Wire contract: docs/hardware/PROTOCOL.md (binding) as pinned by the merged
// host (app/device/). Arduino framework, ArduinoJson 6.x — see firmware/README.md.

#include "config.h"
#include "controller.h"
#include "protocol.h"

static char lineBuf[MAX_LINE_LEN];
static size_t lineLen = 0;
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
      if (lineLen > 0 && lineBuf[lineLen - 1] == '\r') {
        lineLen--;  // tolerate \r\n from serial monitors
      }
      if (lineLen > 0) {
        protocol::handleLine(lineBuf, lineLen);
      }
      lineLen = 0;
    } else if (lineLen < MAX_LINE_LEN - 1) {
      lineBuf[lineLen++] = c;
    } else {
      lineLen = 0;  // over-long line: reject now; buffering restarts at once,
      // so the remainder is parsed (and nacked as invalid_json) at the newline
      protocol::lineOverflow();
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