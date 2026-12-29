# SceneSense Wokwi Hardware Simulation — Claude Code Implementation Brief

**Document type:** Implementation specification  
**Project:** SceneSense  
**Primary goal:** Add a reproducible Wokwi ESP32 simulation that reuses the existing SceneSense firmware and protocol, then validate the simulation in CI where practical.

---

## 1. Mission

Implement a Wokwi-based simulation workflow for the SceneSense ESP32 diffuser controller.

Claude Code must:

1. Inspect the current repository before changing anything.
2. Identify the actual ESP32 firmware entry point, pin assignments, serial protocol, command parser, ACK/NACK behavior, retry/reconnect behavior, and build configuration.
3. Create a Wokwi project that represents the current hardware design as accurately as Wokwi supports.
4. Reuse the existing firmware source. Do **not** create a second or simplified firmware implementation just for the simulator unless Wokwi technically requires a thin simulator-specific adapter. If an adapter is unavoidable, keep it minimal, documented, and tested against the same protocol contract.
5. Create automated validation scenarios and document what the simulation can and cannot prove.
6. Add an optional Wokwi CI workflow. Keep secrets out of source control.
7. Run all locally available checks and report exactly what passed, failed, or could not be run.

The purpose is to validate firmware behavior and electrical control logic before purchasing or assembling the physical prototype. Wokwi is not a substitute for real-world airflow, valve, fragrance, thermal, noise, or electrical testing.

## 2. Product and prototype context

SceneSense is a PC-connected gaming accessory. The host application detects scenes and sends commands to an ESP32-based diffuser controller. The controller operates scent channels and a fan.

The current prototype concept has:

- ESP32 DevKit V1 / ESP32-WROOM-32 class board.
- Five independently controlled scent-valve channels.
- One fan output.
- One status LED.
- PC-to-ESP32 serial communication over USB.
- A separate 12 V actuator/fan power rail and USB 5 V ESP32 power.
- Low-side switching for inductive loads, using suitable logic-level MOSFET drivers and flyback protection.

**Important hardware design cautions:**

- Do not assume an IRF520 module is suitable for direct 3.3 V ESP32 GPIO drive. The physical design should use a genuinely logic-level MOSFET/driver whose on-resistance is specified at an appropriate gate voltage.
- The final valve type is not yet proven. The intended application needs a normally-closed, direct-acting pneumatic valve suitable for low-pressure airflow; a generic water solenoid may require more differential pressure than the blower can provide.
- A small centrifugal blower may be more appropriate than an axial fan when pushing air through a scent cartridge, but physical airflow and noise must be measured.
- Keep the ESP32 USB supply and 12 V load supply separated as designed. If using non-isolated low-side drivers, establish the required common ground. Confirm the actual wiring from the repository's approved design before simulating.
- Do not treat a Wokwi LED or generic motor model as proof that a real valve or blower will work.

## 3. Repository-first investigation

Before editing, inspect:

- Repository instructions: `CLAUDE.md`, `AGENTS.md`, contributing instructions, and relevant docs.
- Firmware directory and build files.
- Existing firmware pin map and wiring documentation.
- Host-side serial protocol implementation.
- Firmware protocol parser and response format.
- Existing unit, integration, and hardware-simulation tests.
- Existing CI workflows and secret conventions.
- Any current hardware BOM, diffuser architecture, or prototype specification.

Produce a short implementation plan first. Follow the repository's existing agent/approval workflow. Do not ask the user questions for details that can be resolved from the repository. Ask only if a critical contradiction or genuinely blocking design decision remains.

### 3.1 Reconcile the pin map

Previous planning discussed this proposed safer GPIO assignment:

| Function | Proposed GPIO |
|---|---:|
| Scent valve 1 | 18 |
| Scent valve 2 | 19 |
| Scent valve 3 | 21 |
| Scent valve 4 | 22 |
| Scent valve 5 | 25 |
| Fan | 23 |
| Status LED | 26 |
| Spare | 27 |

This is a **proposal, not an instruction to overwrite the current firmware mapping blindly**. Inspect the actual board target and firmware first. Check boot-strapping constraints, board pin availability, and existing wiring docs. If the repository already has a different approved mapping, preserve it unless there is a demonstrated hardware issue. If changing pins is necessary, update firmware, tests, Wokwi diagram, pin-map docs, and wiring docs together.

## 4. Suggested repository layout

Adapt to existing repository conventions rather than forcing this exact structure:

```text
simulation/
  wokwi/
    diagram.json
    wokwi.toml
    README.md
    test-plan.md
    tests/
      README.md
      <scenario scripts or test harness files>
  circuits/
    README.md
    mosfet-low-side.md
    flyback-protection.md
    power-distribution.md
```

Also add or update:

- A root or firmware-level README section explaining how to launch the simulation.
- CI workflow under the existing workflow directory, if CI is enabled.
- Firmware build configuration only if required to produce a Wokwi-compatible firmware artifact.

Do not add duplicate documentation if an authoritative equivalent already exists. Update the canonical document and link to it.

## 5. Wokwi project requirements

Create a Wokwi project targeting the actual ESP32 board variant supported by the firmware.

The circuit should represent:

1. ESP32 development board.
2. Five scent-channel outputs.
3. Fan output.
4. Status LED.
5. Driver stages for the outputs, where supported by Wokwi.
6. Flyback protection representation for inductive loads, where supported.
7. Separate 5 V logic and 12 V load rails where the simulator model permits.
8. Shared ground where required by the actual non-isolated driver topology.
9. Clearly named nets/components and readable wiring.

### 5.1 Component-model policy

- Prefer actual Wokwi-supported parts from its documented parts library.
- Verify every component type and attribute against current Wokwi documentation before putting it in `diagram.json`.
- Do not invent part IDs, pin names, JSON attributes, or undocumented simulator features.
- If a specific MOSFET, solenoid, or blower is unavailable, use a clearly labelled representative model or an observable indicator for firmware behavior. Document the limitation.
- Do not claim that a simulated LED proves a real valve driver is electrically safe.
- Keep the diagram legible. Use labels for each scent channel and the fan.
- Make it easy to identify the GPIO-to-load mapping.

Suggested labels (confirm actual channel names from the repository):

- Scent 1 — Pine
- Scent 2 — Sea Breeze
- Scent 3 — Petrichor
- Scent 4 — Smoke
- Scent 5 — Cold Mint
- Fan
- Status

Do not bake these names into firmware if the repository uses different names. They may be diagram labels only.

### 5.2 Wokwi configuration

- Use the official Wokwi ESP32 board and project configuration supported by the current Wokwi workflow.
- Configure the firmware build/artifact path so that local simulation and CI use the same build output.
- Pin toolchain/library versions where the repository already does so.
- Existing firmware compatibility notes indicate Arduino-ESP32 core 2.x may be required if the code uses `ledcSetup` / `ledcAttachPin`, and ArduinoJson 6.x may be required. Verify current source and compile logs; do not upgrade to core 3.x or ArduinoJson 7.x without adapting and testing the code.
- Keep the simulator configuration deterministic and commit all non-secret configuration.

## 6. Firmware behavior to validate

Use the real protocol and firmware behavior discovered in the repository. Do not invent a new command syntax.

At minimum, create test scenarios for:

### 6.1 Startup and readiness

- ESP32 boots successfully.
- Outputs begin in a safe OFF state.
- Status LED indicates the documented startup/ready state.
- Firmware emits the expected startup or handshake response.
- Host can establish the expected serial handshake.
- No valve or fan output is activated during boot unless explicitly required by the current design.

### 6.2 Individual scent channels

For each of the five channels:

- Send a valid activation command through the real protocol.
- Verify only the intended GPIO/output becomes active.
- Verify unrelated scent channels remain inactive.
- Send the corresponding stop/deactivation command if supported.
- Verify the output returns to OFF.
- Verify invalid channel IDs are rejected safely.

### 6.3 Fan behavior

- Verify fan OFF at startup.
- Verify fan ON command activates the correct output.
- Verify fan OFF command deactivates it.
- If firmware supports PWM, validate the supported duty range and boundary values.
- Do not assume a simulated motor's mechanical behavior matches the physical blower.

### 6.4 Protocol and fault handling

Validate the actual implementation of:

- Valid command.
- Malformed command.
- Missing or invalid fields.
- Unsupported command.
- Invalid scent/channel identifier.
- ACK response.
- NACK/error response.
- Duplicate command handling, if implemented.
- Timeout behavior, if implemented.
- Reconnect/handshake behavior, if implemented.
- Safe output state after malformed input or communication loss, if specified.

For retries and reconnects, pay special attention to command identity. The physical system must avoid accidental duplicate scent activation. If the protocol creates a fresh command ID after reconnect, document the possible duplicate-actuation risk and add a test or issue; do not silently redesign the protocol in this task unless the repository's existing requirements authorize it.

### 6.5 Concurrency and safety

- Test simultaneous or overlapping channel commands only if the firmware/protocol supports them.
- Verify the documented arbitration/priority policy.
- Verify outputs are bounded to valid states.
- Verify reset/reboot returns outputs to the documented safe state.
- Verify unknown input cannot energize an output.
- Verify all output pins are explicitly initialized.

## 7. Automated test strategy

Use the lightest reliable mechanism supported by Wokwi and the repository.

Possible layers:

1. **Firmware compile check** — compile the actual firmware with pinned dependencies.
2. **Wokwi simulation test** — execute the actual firmware in Wokwi and observe serial output and/or GPIO behavior using supported Wokwi test APIs.
3. **Host protocol tests** — run existing host-side tests against the same protocol contract.
4. **Circuit review** — verify the schematic/diagram wiring against the documented pin map and driver topology.

Do not create a fragile test framework if Wokwi's supported automation does not provide the required capability. In that case, provide a reproducible manual simulation procedure and clearly label it as manual.

### 7.1 Test evidence

For each scenario, record:

- Scenario ID and purpose.
- Input command or stimulus.
- Expected serial response.
- Expected output state.
- Actual result.
- Pass/fail.
- Whether it was automated or manually observed.

Keep logs or CI artifacts where practical. Avoid committing large generated binaries or transient logs.

### 7.2 Required test scenarios

At minimum, provide these named scenarios:

| ID | Scenario | Expected result |
|---|---|---|
| SIM-001 | Boot and safe state | Firmware boots; all actuator outputs OFF |
| SIM-002 | Serial handshake | Host/device handshake follows existing protocol |
| SIM-003 | Scent channel 1 | Only channel 1 activates |
| SIM-004 | Scent channel 2 | Only channel 2 activates |
| SIM-005 | Scent channel 3 | Only channel 3 activates |
| SIM-006 | Scent channel 4 | Only channel 4 activates |
| SIM-007 | Scent channel 5 | Only channel 5 activates |
| SIM-008 | Fan control | Correct fan output toggles |
| SIM-009 | Invalid command | Rejected; outputs remain safe |
| SIM-010 | Malformed input | Rejected or ignored safely |
| SIM-011 | Reboot/reset | Outputs return to safe state |
| SIM-012 | Reconnect/retry | Matches documented protocol; no unintended activation |

If the existing firmware does not support a listed operation, mark it **not applicable** with the reason. Do not add unsupported behavior merely to make the test pass.

## 8. Wokwi CI and token handling

The user may provide a Wokwi CI token if required. Do not request or place the token in source files, Markdown, terminal command history, screenshots, test logs, or committed workflow files.

### 8.1 Preferred secret setup

Use the repository's existing CI provider and secret conventions. For GitHub Actions, use a repository or environment secret named:

```text
WOKWI_CLI_TOKEN
```

Access it only through the CI secret context, for example:

```yaml
env:
  WOKWI_CLI_TOKEN: ${{ secrets.WOKWI_CLI_TOKEN }}
```

This is a pattern, not a complete workflow. Verify the official current Wokwi CLI/CI instructions before choosing exact commands, action versions, or configuration.

### 8.2 Security requirements

- Never echo or print the token.
- Never write the token into a tracked file.
- Never hard-code the token in `wokwi.toml`, `diagram.json`, shell scripts, or tests.
- Do not ask the user to paste the token into chat unless there is no secure alternative. Prefer asking the user to add it directly to the repository's CI secrets.
- If local CLI authentication is needed, use the official documented secure login/environment-variable flow.
- Ensure logs redact secret values.
- Do not run untrusted pull-request code with access to secrets.
- Use least-privilege permissions and avoid exposing secrets to forked PR workflows.
- Do not commit a local `.env` or credentials file. Add safe placeholders to `.env.example` only if needed.

### 8.3 CI behavior

The CI workflow should:

1. Trigger on relevant firmware, simulation, and workflow changes.
2. Check out the repository.
3. Install/pin required toolchain and Wokwi CLI versions according to official documentation.
4. Compile the actual firmware.
5. Run Wokwi simulation tests if the supported CLI workflow allows it.
6. Fail clearly when a required simulation assertion fails.
7. Upload useful logs/artifacts without exposing secrets.
8. Run safely on pull requests. If a secret is unavailable to forked PRs, skip the authenticated simulation step with a clear explanation while still running non-secret compile and unit tests.

Do not claim CI validation is working until the workflow has actually completed successfully.

## 9. Documentation requirements

Create or update `simulation/wokwi/README.md` with:

- What the simulation covers.
- What it does not cover.
- Prerequisites.
- How to open/run the project in Wokwi.
- How to build the firmware locally.
- How to run automated tests.
- How to interpret outputs and serial logs.
- How to configure CI secrets securely.
- Troubleshooting steps.
- Exact board, pin map, firmware target, and dependency versions.
- Links to official Wokwi documentation used.

Create `simulation/wokwi/test-plan.md` with all scenarios and expected results.

Create/update circuit notes for:
- Low-side MOSFET driver assumptions.
- Flyback diode orientation.
- Supply separation and common ground.
- Fuse placement and current budget.
- Known simulator limitations.

Keep physical electrical design claims separate from simulation observations.

## 10. Explicit non-goals

Do not attempt to prove or simulate these as if Wokwi can validate them:

- Actual valve opening pressure or flow coefficient.
- Airflow through a real scent cartridge.
- Fragrance intensity, mixing, residual scent, or dispersion.
- Human exposure, inhalation safety, or material compatibility.
- Fan noise, vibration, bearing life, or thermal performance.
- Real MOSFET temperature under the final load.
- Power-supply transient performance under the actual physical load.
- Real-world duplicate physical actuation under all USB/serial failure modes.

These require datasheet review, bench measurements, and physical prototype testing.

## 11. Physical validation handoff

After simulation passes, produce a short **physical validation checklist** for the first one-channel prototype:

1. Verify the exact ESP32 board and pinout.
2. Verify the chosen valve is normally closed, direct acting, rated for the intended gas/air use, and can operate at the available pressure.
3. Verify the driver MOSFET is fully enhanced at the ESP32 logic voltage and can handle coil/fan current with thermal margin.
4. Verify flyback diode polarity and rating.
5. Verify the 12 V supply, fuse, wire gauge, connectors, and measured load current.
6. Verify common-ground topology where applicable.
7. Verify the ESP32 remains powered and stable while the load switches.
8. Test one valve channel before populating all five.
9. Measure airflow through the actual cartridge and record fan noise.
10. Confirm no unintended activation during boot, reconnect, invalid commands, or host shutdown.

Do not recommend purchasing five valves or building the full five-channel assembly until one complete channel has been physically validated.

## 12. Definition of done

This task is complete only when:

- [ ] Existing firmware and protocol have been inspected and documented.
- [ ] Pin mapping in firmware, Wokwi diagram, and documentation is consistent.
- [ ] Wokwi project opens and uses the actual firmware build.
- [ ] All five scent outputs, fan, and status indicator are represented.
- [ ] Simulator limitations and any placeholder components are clearly documented.
- [ ] Required test scenarios exist; unsupported scenarios are explicitly marked N/A.
- [ ] Local firmware build succeeds, or a precise blocker is documented.
- [ ] Wokwi automated tests pass, if supported and configured; otherwise manual steps are reproducible and labelled accurately.
- [ ] Host protocol tests remain passing.
- [ ] CI workflow is added only if it can be implemented safely and reproducibly.
- [ ] No secrets or generated credentials are committed.
- [ ] Physical validation checklist is included.
- [ ] Documentation is updated and links are valid.
- [ ] A concise implementation report lists files changed, commands run, results, known gaps, and next physical prototype steps.

## 13. Required final report from Claude Code

At completion, report:

1. Repository findings and any conflicts discovered.
2. Files created or modified.
3. Actual board target and final GPIO map.
4. Wokwi components used and any substitutes.
5. Firmware build command and result.
6. Simulation/test commands and results.
7. CI workflow behavior and whether it was actually executed.
8. Any Wokwi token setup the user must complete.
9. Known limitations and tests that still require physical hardware.
10. Recommended next step for the one-channel bench prototype.

Be precise. Distinguish **implemented**, **locally tested**, **Wokwi tested**, **CI tested**, and **physically verified**. Never report a test as passed unless it was actually executed and its result observed.
