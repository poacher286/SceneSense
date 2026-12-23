#pragma once

#include <Arduino.h>

// Hardware actuation: one valve per cartridge, one PWM fan, non-blocking
// diffusion timer. All functions are safe to call from loop() context only.
namespace controller {

void begin();  // GPIO + LEDC setup; safe startup state (all outputs off).
void start(int cartridgeIdx, int intensityPercent, float durationS);
void stop();  // Immediately close all valves, fan off, cancel timer.
void tick();  // Ends a running diffusion once its deadline passes.
bool running();
unsigned long uptimeS();

}  // namespace controller