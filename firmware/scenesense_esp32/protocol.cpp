#include "protocol.h"

#include <ArduinoJson.h>

#include "config.h"
#include "controller.h"

// Last successfully-activated id, for dedupe (see handleActivate). Cleared on
// every hello/reset: the host restarts its id counter per app launch
// (SerialController.start builds a fresh MessageIds), so a stale id from a
// previous session would swallow that session's first activate.
static char lastId[64] = "";

static void sendJson(DynamicJsonDocument &doc) {
  String out;
  serializeJson(doc, out);  // compact by default
  Serial.println(out);
}

static void sendNack(const char *id, const char *error) {
  DynamicJsonDocument doc(256);
  if (id != nullptr) {
    doc["id"] = id;
  }
  doc["type"] = "nack";
  doc["payload"]["error"] = error;
  sendJson(doc);
}

static void sendAck(const char *id) {
  DynamicJsonDocument doc(128);
  doc["id"] = id;
  doc["type"] = "ack";
  sendJson(doc);
}

static int cartridgeIndexOf(const char *name) {
  for (int i = 0; i < CARTRIDGE_COUNT; i++) {
    if (strcmp(name, CARTRIDGE_NAMES[i]) == 0) {
      return i;
    }
  }
  return -1;
}

static void handleHello(const char *id) {
  lastId[0] = '\0';  // new host session: its ids restart at cmd-1
  DynamicJsonDocument doc(256);
  doc["id"] = id;
  doc["type"] = "hello_response";
  doc["payload"]["device"] = "ESP32";
  doc["payload"]["firmware"] = FW_VERSION;
  // setup() has completed by the time any line can be parsed, so the device
  // is always "ready" here (the booting window is not observable over serial).
  doc["payload"]["status"] = "ready";
  sendJson(doc);
}

static void handleStatus(const char *id) {
  DynamicJsonDocument doc(256);
  doc["id"] = id;
  doc["type"] = "status_response";
  doc["payload"]["state"] = controller::running() ? "busy" : "ready";
  doc["payload"]["uptime"] = controller::uptimeS();
  doc["payload"]["firmware"] = FW_VERSION;
  sendJson(doc);
}

static void handleActivate(const char *id, DynamicJsonDocument &doc) {
  // Host retries an activate that got no ack with the SAME id
  // (serial_controller._send_command). Ack the duplicate without re-firing so
  // one scene change never diffuses twice (issue #20: dedupe by id).
  if (lastId[0] != '\0' && strlen(id) < sizeof(lastId) &&
      strcmp(id, lastId) == 0) {
    sendAck(id);
    return;
  }

  if (!doc["payload"].is<JsonObject>()) {
    sendNack(id, ERR_INVALID_PAYLOAD);
    return;
  }
  JsonObject payload = doc["payload"].as<JsonObject>();

  if (!payload["cartridge"].is<const char *>()) {
    sendNack(id, ERR_INVALID_PAYLOAD);
    return;
  }
  int idx = cartridgeIndexOf(payload["cartridge"].as<const char *>());
  if (idx < 0) {
    sendNack(id, ERR_INVALID_CARTRIDGE);
    return;
  }

  if (!payload["intensity"].is<float>()) {
    sendNack(id, ERR_INVALID_PAYLOAD);
    return;
  }
  float intensityF = payload["intensity"].as<float>();
  if (intensityF != (int)intensityF) {
    sendNack(id, ERR_INVALID_INTENSITY);
    return;
  }
  int intensity = (int)intensityF;
  if (intensity < 0 || intensity > 100) {
    sendNack(id, ERR_INVALID_INTENSITY);
    return;
  }

  if (!payload["duration"].is<float>()) {
    sendNack(id, ERR_INVALID_PAYLOAD);
    return;
  }
  float durationS = payload["duration"].as<float>();
  if (durationS <= 0.0f || durationS > (float)MAX_DURATION_S) {
    sendNack(id, ERR_INVALID_DURATION);
    return;
  }

  // Store only ids that fit: truncating a >=64-char id would poison lastId,
  // and a later short prefix id would then false-dedupe against the fragment.
  // The dedupe check above already skips over-long ids — keep store symmetric
  // (host ids are "cmd-N", so the contract never sees a long one in practice).
  if (strlen(id) < sizeof(lastId)) {
    strncpy(lastId, id, sizeof(lastId) - 1);
    lastId[sizeof(lastId) - 1] = '\0';
  }
  controller::start(idx, intensity, durationS);
  sendAck(id);  // diffusion runs in the background; ack stays < 50 ms
}

void protocol::handleLine(const char *line, size_t len) {
  DynamicJsonDocument doc(1024);
  DeserializationError err = deserializeJson(doc, line, len);
  if (err != DeserializationError::Ok || !doc.is<JsonObject>()) {
    sendNack(nullptr, ERR_INVALID_JSON);
    return;
  }
  const char *id = doc["id"].is<const char *>() ? doc["id"].as<const char *>()
                                                : nullptr;
  const char *type =
      doc["type"].is<const char *>() ? doc["type"].as<const char *>() : nullptr;
  if (id == nullptr || type == nullptr) {
    sendNack(id, ERR_INVALID_PAYLOAD);
    return;
  }

  if (strcmp(type, "hello") == 0) {
    handleHello(id);
  } else if (strcmp(type, "heartbeat") == 0) {
    DynamicJsonDocument hb(128);
    hb["id"] = id;
    hb["type"] = "heartbeat_response";
    sendJson(hb);  // silent at log level: ~17k lines/day at the 5 s cadence
  } else if (strcmp(type, "activate") == 0) {
    handleActivate(id, doc);
  } else if (strcmp(type, "stop") == 0) {
    controller::stop();
    sendAck(id);
  } else if (strcmp(type, "status") == 0) {
    handleStatus(id);
  } else if (strcmp(type, "reset") == 0) {
    sendAck(id);
    lastId[0] = '\0';  // belt-and-braces: a reboot clears it anyway
    delay(10);  // let the ack reach the host before the reboot
    ESP.restart();
  } else {
    sendNack(id, ERR_INVALID_COMMAND);
  }
}

void protocol::lineOverflow() {
  sendNack(nullptr, ERR_INVALID_JSON);
}