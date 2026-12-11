/*
 * ProductDNA – ESP-12E (ESP8266) Physical Tamper Sensor Firmware
 *
 * Hardware Wiring:
 *   Reed Sensor Module S   -> D2 (GPIO 4)
 *   Reed Sensor Module +   -> 3.3V
 *   Reed Sensor Module -   -> GND
 *
 * Serial Protocol (115200 baud, newline-terminated):
 *   DEVICE_CLOSED      (magnet near reed switch / enclosure closed)
 *   TAMPER_DETECTED    (magnet away / enclosure opened)
 *
 * IMPORTANT – VERIFY OUTPUT POLARITY ON YOUR ACTUAL MODULE FIRST:
 *   Three-pin reed sensor modules vary by manufacturer:
 *     - Active-LOW comparator modules (e.g. many KY-021 / LM393 boards) output LOW
 *       when the magnet is near and HIGH when the magnet is removed.
 *     - Active-HIGH modules / NO reed switches with pull-down output HIGH when
 *       the magnet is near and LOW when removed.
 *   Set CLOSED_PIN_LEVEL below after testing with a magnet in Serial Monitor (115200 baud).
 */

#include <Arduino.h>

// ── Pin & Timing Configuration ───────────────────────────────────────────────
static const uint8_t REED_PIN = 4;            // NodeMCU D2 = GPIO 4
static const unsigned long SERIAL_BAUD = 115200;
static const unsigned long DEBOUNCE_MS = 60;  // Ignore brief fluctuations < 60 ms
static const unsigned long STARTUP_STABILIZE_MS = 200;

// Change to HIGH if your 3-pin module outputs HIGH when the magnet is near.
static const int CLOSED_PIN_LEVEL = LOW;

// Set to true only if your bare switch needs the ESP8266 internal pull-up.
// Most 3-pin sensor modules have an onboard pull-up/comparator resistor.
static const bool USE_INTERNAL_PULLUP = false;

// ── Runtime State ────────────────────────────────────────────────────────────
int lastRawReading = -1;
int stablePinLevel = -1;
unsigned long lastBounceTimeMs = 0;
bool initialStateSent = false;
String serialCmdBuffer = "";

static bool isEnclosureClosed(int pinLevel) {
  return pinLevel == CLOSED_PIN_LEVEL;
}

static void emitStateMessage(int pinLevel) {
  bool closed = isEnclosureClosed(pinLevel);
  if (closed) {
    Serial.println("DEVICE_CLOSED");
    digitalWrite(LED_BUILTIN, HIGH);  // LED OFF (active-LOW on ESP-12E) when closed
  } else {
    Serial.println("TAMPER_DETECTED");
    digitalWrite(LED_BUILTIN, LOW);   // LED ON when enclosure opened / tampered
  }
}

static void handleHostCommand(const String& cmd) {
  if (cmd == "STATUS" || cmd == "PING") {
    if (stablePinLevel != -1) {
      emitStateMessage(stablePinLevel);
    }
  }
}

void setup() {
  pinMode(REED_PIN, USE_INTERNAL_PULLUP ? INPUT_PULLUP : INPUT);
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, HIGH);

  Serial.begin(SERIAL_BAUD);
  delay(STARTUP_STABILIZE_MS);

  // Sample initial stabilized pin state and emit startup status once
  int initialReading = digitalRead(REED_PIN);
  lastRawReading = initialReading;
  stablePinLevel = initialReading;
  lastBounceTimeMs = millis();

  emitStateMessage(stablePinLevel);
  initialStateSent = true;
}

void loop() {
  unsigned long now = millis();
  int reading = digitalRead(REED_PIN);

  if (reading != lastRawReading) {
    lastBounceTimeMs = now;
    lastRawReading = reading;
  }

  // Only accept a state change after the signal remains stable for DEBOUNCE_MS
  if ((now - lastBounceTimeMs) >= DEBOUNCE_MS) {
    if (reading != stablePinLevel || !initialStateSent) {
      stablePinLevel = reading;
      initialStateSent = true;
      emitStateMessage(stablePinLevel);
    }
  }

  // Optional non-blocking host query handling (e.g., STATUS)
  while (Serial.available() > 0) {
    char c = static_cast<char>(Serial.read());
    if (c == '\n' || c == '\r') {
      serialCmdBuffer.trim();
      if (serialCmdBuffer.length() > 0) {
        serialCmdBuffer.toUpperCase();
        handleHostCommand(serialCmdBuffer);
      }
      serialCmdBuffer = "";
    } else if (serialCmdBuffer.length() < 32) {
      serialCmdBuffer += c;
    }
  }

  delay(5);
}
