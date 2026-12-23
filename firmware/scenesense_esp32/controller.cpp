#include "controller.h"

#include "config.h"

static const uint8_t FAN_CHANNEL = 0;
static bool active = false;
static unsigned long endMs = 0;

void controller::begin() {
  for (int i = 0; i < CARTRIDGE_COUNT; i++) {
    pinMode(CARTRIDGE_VALVE_PINS[i], OUTPUT);
    digitalWrite(CARTRIDGE_VALVE_PINS[i], LOW);  // safe startup: valves closed
  }
  pinMode(PIN_STATUS_LED, OUTPUT);
  digitalWrite(PIN_STATUS_LED, HIGH);
  // LEDC 2.x API (ledcSetup/ledcAttachPin). arduino-esp32 3.x REMOVED these
  // (replaced by pin-based ledcAttach/ledcWriteChannel) — build with core 2.x.
  ledcSetup(FAN_CHANNEL, FAN_PWM_FREQ_HZ, FAN_PWM_RES_BITS);
  ledcAttachPin(PIN_FAN_PWM, FAN_CHANNEL);
  ledcWrite(FAN_CHANNEL, 0);
}

void controller::start(int cartridgeIdx, int intensityPercent,
                       float durationS) {
  stop();  // replace semantics: one valve at a time (DIFFUSER.md Phase 1)
  digitalWrite(CARTRIDGE_VALVE_PINS[cartridgeIdx], HIGH);
  ledcWrite(FAN_CHANNEL, (uint32_t)intensityPercent * 255 / 100);
  unsigned long ms = (unsigned long)(durationS * 1000.0f + 0.5f);
  unsigned long cap = (unsigned long)MAX_DURATION_S * 1000UL;
  endMs = millis() + (ms > cap ? cap : ms);  // validation caps too; belt-and-braces
  active = true;
}

void controller::stop() {
  for (int i = 0; i < CARTRIDGE_COUNT; i++) {
    digitalWrite(CARTRIDGE_VALVE_PINS[i], LOW);
  }
  ledcWrite(FAN_CHANNEL, 0);
  active = false;
}

void controller::tick() {
  if (active && (long)(millis() - endMs) >= 0) {
    stop();
  }
}

bool controller::running() { return active; }

unsigned long controller::uptimeS() { return millis() / 1000UL; }