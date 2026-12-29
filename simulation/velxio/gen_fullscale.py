# Generates the SceneSense full-scale Velxio project (.vlx):
# real firmware (repo copy + LEDC 3.x sim shim) + 6 driver channels + status LED + 12 V rail.
# Source of truth for scenesense-fullscale.vlx - regenerate after firmware changes:
#   python simulation/velxio/gen_fullscale.py
import itertools
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FW = os.path.normpath(os.path.join(HERE, "..", "..", "firmware", "scenesense_esp32"))
OUT = os.path.join(HERE, "scenesense-fullscale.vlx")
MINUS = "−"  # U+2212: cap-elec-470u negative pin name


def read(name):
    with open(os.path.join(FW, name), encoding="utf-8") as f:
        return f.read()


# ---- firmware: verbatim except controller.cpp gets the LEDC sim shim ----
cc = read("controller.cpp")

old1 = "static const uint8_t FAN_CHANNEL = 0;\nstatic bool active = false;\nstatic unsigned long endMs = 0;\n"
new1 = (
    old1
    + """
// SIM SHIM (simulation copy only - repo firmware targets arduino-esp32 core
// 2.x): version-conditional LEDC so this file also builds on core 3.x, which
// removed the channel-based API (ledcSetup/ledcAttachPin/ledcWrite(ch,..)).
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
static void fanAttach() { ledcAttach(PIN_FAN_PWM, FAN_PWM_FREQ_HZ, FAN_PWM_RES_BITS); }
static void fanDuty(uint32_t duty) { ledcWrite(PIN_FAN_PWM, duty); }
#else
static void fanAttach() {
  ledcSetup(FAN_CHANNEL, FAN_PWM_FREQ_HZ, FAN_PWM_RES_BITS);
  ledcAttachPin(PIN_FAN_PWM, FAN_CHANNEL);
}
static void fanDuty(uint32_t duty) { ledcWrite(FAN_CHANNEL, duty); }
#endif
"""
)
assert cc.count(old1) == 1
cc = cc.replace(old1, new1)

old2 = """  // LEDC 2.x API (ledcSetup/ledcAttachPin). arduino-esp32 3.x REMOVED these
  // (replaced by pin-based ledcAttach/ledcWriteChannel) — build with core 2.x.
  ledcSetup(FAN_CHANNEL, FAN_PWM_FREQ_HZ, FAN_PWM_RES_BITS);
  ledcAttachPin(PIN_FAN_PWM, FAN_CHANNEL);
  ledcWrite(FAN_CHANNEL, 0);
"""
assert cc.count(old2) == 1
cc = cc.replace(old2, "  fanAttach();\n  fanDuty(0);\n")

old3 = "ledcWrite(FAN_CHANNEL, (uint32_t)intensityPercent * 255 / 100);"
assert cc.count(old3) == 1
cc = cc.replace(old3, "fanDuty((uint32_t)intensityPercent * 255 / 100);")

old4 = "ledcWrite(FAN_CHANNEL, 0);"
assert cc.count(old4) == 1  # only stop() left after old2 replacement
cc = cc.replace(old4, "fanDuty(0);")

firmware = {
    "sketch.ino": read("scenesense_esp32.ino"),
    "config.h": read("config.h"),
    "controller.h": read("controller.h"),
    "controller.cpp": cc,
    "protocol.h": read("protocol.h"),
    "protocol.cpp": read("protocol.cpp"),
}

# ---- hardware ----
components = []
wires = []
pos = {}


def C(cid, meta, x, y, props=None):
    components.append(
        {
            "id": cid,
            "metadataId": meta,
            "x": x,
            "y": y,
            "properties": props if props is not None else {},
        }
    )
    pos[cid] = (x, y)


def W(c1, p1, c2, p2, color):
    x1, y1 = pos[c1]
    x2, y2 = pos[c2]
    wires.append(
        {
            "id": f"w{len(wires) + 1:03d}",
            "waypoints": [],
            "start": {"componentId": c1, "pinName": p1, "x": x1, "y": y1},
            "end": {"componentId": c2, "pinName": p2, "x": x2, "y": y2},
            "color": color,
        }
    )


RED, GREEN, DARK, ORANGE = "#e74c3c", "#27ae60", "#2c3e50", "#f39c12"

pos["esp32"] = (50, 50)  # the board lives in `boards`, not `components`

# power section
C(
    "psu",
    "power-supply",
    430,
    60,
    {"mode": "dc", "voltage": 12, "frequency": 50, "currentLimit": 1},
)
C("cbulk", "cap-elec-470u", 560, 60, {"value": "470u", "voltage": "25"})
C("ccer", "cap-100n", 650, 140, {"value": "100n"})

# channels: (key, esp32 gpio pin, indicator color, coil stand-in ohms, wattage)
# wattage from P=V^2/R at 12 V: 100R -> 1.44 W (use 2 W); fan 68R -> 2.12 W, 176 mA
# stays under the 2N7000 200 mA I_D rating (47R measured 201.9 mA - circuit check caught it).
CHANNELS = [
    ("pine", "18", "green", "100", "2"),
    ("cm", "5", "blue", "100", "2"),
    ("pet", "21", "purple", "100", "2"),
    ("sb", "19", "white", "100", "2"),
    ("smoke", "22", "yellow", "100", "2"),
    ("fan", "23", "orange", "68", "5"),
]
for k, (key, pin, color, coil_r, coil_w) in enumerate(CHANNELS):
    y = 300 + k * 240
    C(f"{key}_rg", "resistor", 430, y, {"value": "220", "power": "0.25"})
    C(f"{key}_rp", "resistor", 520, y + 70, {"value": "100000", "power": "0.25"})
    C(f"{key}_q", "mosfet-2n7000", 610, y)
    C(f"{key}_cr", "resistor", 720, y - 30, {"value": coil_r, "power": coil_w})
    C(f"{key}_cl", "inductor", 820, y - 30, {"value": "100m"})
    C(f"{key}_d", "diode-1n4007", 920, y - 90)
    C(f"{key}_il", "led", 1000, y - 90, {"color": color})
    C(f"{key}_ri", "resistor", 1080, y - 30, {"value": "1000", "power": "0.25"})
    # gate network (green)
    W("esp32", pin, f"{key}_rg", "1", GREEN)
    W(f"{key}_rg", "2", f"{key}_q", "G", GREEN)
    W(f"{key}_rp", "1", f"{key}_q", "G", GREEN)
    # coil / drain / flyback (red)
    W(f"{key}_cr", "2", f"{key}_cl", "1", RED)
    W(f"{key}_cl", "2", f"{key}_q", "D", RED)
    W(f"{key}_cl", "2", f"{key}_d", "A", RED)
    # energized indicator: +12V -> LED -> 1k -> drain node (orange)
    W(f"{key}_il", "C", f"{key}_ri", "1", ORANGE)
    W(f"{key}_ri", "2", f"{key}_cl", "2", ORANGE)

# status LED (GPIO2, active-high: solid=ready, 4 Hz blink=diffusing)
y = 300 + 6 * 240
C("rs", "resistor", 430, y, {"value": "220", "power": "0.25"})
C("ls", "led", 530, y, {"color": "red"})
W("esp32", "2", "rs", "1", GREEN)
W("rs", "2", "ls", "A", RED)

# GND bus chain (dark)
gnd_pts = [("psu", "GND"), ("esp32", "GND"), ("cbulk", MINUS), ("ccer", "2")]
for key, *_ in CHANNELS:
    gnd_pts += [(f"{key}_rp", "2"), (f"{key}_q", "S")]
gnd_pts.append(("ls", "C"))
for (c1, p1), (c2, p2) in itertools.pairwise(gnd_pts):
    W(c1, p1, c2, p2, DARK)

# +12 V rail chain (red): psu -> bulk/decoupling -> per-channel coil/flyback/indicator taps
rail_pts = [("psu", "SIG"), ("cbulk", "+"), ("ccer", "1")]
for key, *_ in CHANNELS:
    rail_pts += [(f"{key}_cr", "1"), (f"{key}_d", "C"), (f"{key}_il", "A")]
for (c1, p1), (c2, p2) in itertools.pairwise(rail_pts):
    W(c1, p1, c2, p2, RED)

proj = {
    "format": "velxio-project",
    "version": 1,
    "exportedAt": "2026-12-29T00:00:00.000Z",
    "name": "SceneSense full-scale simulation",
    "boards": [
        {
            "id": "esp32",
            "boardKind": "esp32",
            "x": 50,
            "y": 50,
            "activeFileGroupId": "group-esp32",
            "languageMode": "arduino",
            "serialBaudRate": 0,
        }
    ],
    "fileGroups": {
        "group-esp32": [{"name": n, "content": c} for n, c in firmware.items()]
    },
    "components": components,
    "wires": wires,
    "activeBoardId": "esp32",
}
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(proj, f, indent=1, ensure_ascii=False)
print(f"wrote {OUT}")
print(f"components={len(components)} wires={len(wires)} firmware_files={len(firmware)}")
print(
    f"shim present: {'fanAttach' in cc}, verbatim .ino: {firmware['sketch.ino'].startswith('// SceneSense ESP32 diffuser firmware')}"
)
