/*
  ============================================================================
   Petri dish lid station  -  LOCAL TEST SKETCH  (Arduino Mega 2560 only)
  ============================================================================
   Runs on the Mega alone - no laptop program needed. Upload it, open the
   Serial Monitor (115200 baud, line ending "Newline") and type commands.

   The same sketch works with the interface (gui.py): close the Serial
   Monitor, start gui.py, pick the Mega's COM port and press Connect.
   Replies the interface reads:
     READY  PONG  OK:<CMD>  DONE:<CMD>  FAIL:<CMD>  STATE:<...>
     ESTOP:ACTIVE  ESTOP:RELEASED  ERR:ESTOP  ERR:BUSY  ERR:NO_DISH

   HOW TO TEST BLOCK BY BLOCK
   --------------------------
   Test the single parts first, then the full functions:

     1. LEDS                 -> red, yellow, green light up one after another
     2. MONITOR              -> live print of both sensors, buttons and E-stop
                                (type MONITOR again to stop it)
     3. PUMP ON / PUMP OFF   -> pump relay clicks
        VALVE ON / VALVE OFF -> valve relay clicks
     4. SG STANDBY / SG HOLD / SG 1250    -> SG90 gripper servo (pulse in us)
     5. DS HOME / DS CLOSE  / DS 1222     -> 270-degree digital servo (pulse in us)
        Positions come from the calibration sketches - see BLOCK 2.
     6. OPEN, RELEASE_VACUUM, RELEASE_GRIPPER, CLOSE  -> full functions
        (OPEN and CLOSE also start with the push buttons)

   Type HELP at any time for the list, STATUS for the current state.

   WHAT THE FUNCTIONS DO
   ---------------------
   Step 0 of every function checks the start position of both servos (table
   in BLOCK 2). A servo that is somewhere else is moved there first.

   OPEN             (does not check the sensors)
                    0. start position: digital servo HOME, SG90 STANDBY
                    1. SG90 -> HOLD (grip the dish)
                    2. wait 2 s
                    3. digital servo  home -> close position (180 deg)
                    4. vacuum pump ON
                    5. wait 1 s
                    6. digital servo  180 -> home   (pump still ON = lid lifted)
                    7. wait 2 s, then vacuum pump OFF

   RELEASE_VACUUM   0. start position: digital servo HOME
                    1. pump OFF   2. valve ON   3. wait 3 s   4. valve OFF
                    5. then watch the sensor: dish taken OUT and put BACK
                       -> pump ON again

   RELEASE_GRIPPER  0. start position: digital servo HOME
                    1. SG90 -> STANDBY (gripper open)
                    2. then watch the sensor: dish taken OUT and put BACK
                       -> SG90 back to HOLD

   CLOSE            1. both ultrasonic sensors must see the dish (else refused)
                    2. start position: digital servo HOME, SG90 HOLD
                       (gripper in STANDBY = open -> closed first, wait 2 s)
                    3. pump OFF? -> turn it ON first, wait 2 s
                    4. digital servo  home -> close position (180 deg)
                    5. at 180 deg: vacuum pump OFF
                    6. valve ON, arm stays at 180 deg for 3 s (lid lets go)
                    7. SG90 -> STANDBY (gripper opens)      } valve
                    8. digital servo  180 -> home           } still ON
                    9. arm is home -> valve OFF

   E-STOP           Stops everything at once: servos freeze, pump + valve OFF,
                    red LED. When released nothing restarts by itself.

   LEDS             green = ready     yellow = function running
                    yellow blinking  = waiting for the dish to come back
                    red = E-stop  (3 short red blinks = function refused/failed)
*/

#include <Servo.h>


// ============================================================================
//  BLOCK 1 - PINS
// ============================================================================
const int ESTOP_PIN         = 2;    // E-stop signal from the 12 V -> 5 V divider
const int DIGITAL_SERVO_PIN = 9;    // 270-degree digital servo (lid arm)
const int SG_SERVO_PIN      = 11;   // SG90 servo (dish gripper)
const int PUMP_PIN          = 22;   // relay 2 - vacuum pump
const int VALVE_PIN         = 23;   // relay 1 - vent valve

const int ULTRA1_TRIG       = 30;   // ultrasonic sensor 1 - trigger
const int ULTRA1_ECHO       = 31;   // ultrasonic sensor 1 - echo
const int ULTRA2_TRIG       = 7;    // ultrasonic sensor 2 - trigger
const int ULTRA2_ECHO       = 6;    // ultrasonic sensor 2 - echo

const int OPEN_BTN          = 32;   // push button between pin and GND
const int CLOSE_BTN         = 33;   // push button between pin and GND

const int RED_LED           = 36;
const int GREEN_LED         = 37;
const int YELLOW_LED        = 38;


// ============================================================================
//  BLOCK 2 - SETTINGS  (adjust these while testing)
// ============================================================================
// Servo positions are pulse widths in microseconds (us), taken from the
// calibration sketches:
//   279_Digital_servo_motor_check.ino   (digital servo, pin 9)
//   sg90_calibration_25.11.2026.ino     (SG90, pin 11)

// --- digital servo (270 degrees) ---
const int DS_HOME_US      = 525;    // home = 0 deg. The calibration sketch sent 0 us,
                                    // which the Servo library raises to its minimum,
                                    // 544 us - so 544 us is where home really was.
const int DS_CLOSE_US     = 1900;   // close position = exactly 180 deg (calibrated)
const int DS_LIMIT_MIN_US = 400;    // never send less than this ...
const int DS_LIMIT_MAX_US = 2400;   // ... or more than this
const int DS_PULSE_STEP   = 5;      // us per step   } same speed as the
const unsigned long DS_STEP_MS = 10;   // ms per step } calibration sketch

// --- SG90 gripper servo ---
const int SG_STANDBY_US   = 1100;   // calibration "home"   = gripper open (stand by)
const int SG_CENTER_US    = 1250;   // calibration "centre" (only for testing)
const int SG_HOLD_US      = 1425;   // calibration "end"    = gripper closed on the disH
const int SG_LIMIT_MIN_US = 1000;   // test limits from the calibration sketch
const int SG_LIMIT_MAX_US = 2000;
const int SG_PULSE_STEP   = 5;      // us per step   } same speed as the
const unsigned long SG_STEP_MS = 5;    // ms per step } calibration sketch

// --- start positions, checked before each function ---
// If a servo is not where the function needs it, it is moved there FIRST and
// then the function starts.  ANY = this servo is not checked.
const int ANY = -1;
//                                   digital servo       gripper (SG90)
const int OPEN_START_DS     = DS_HOME_US;  const int OPEN_START_SG     = SG_STANDBY_US;
const int CLOSE_START_DS    = DS_HOME_US;  const int CLOSE_START_SG    = SG_HOLD_US;
const int RELVAC_START_DS   = DS_HOME_US;  const int RELVAC_START_SG   = ANY;
const int RELGRIP_START_DS  = DS_HOME_US;  const int RELGRIP_START_SG  = ANY;

// --- timings from the flow chart ---
const unsigned long GRIP_SETTLE_MS  = 2000;   // OPEN: wait after gripping, before the digital servo
const unsigned long VACUUM_BUILD_MS = 1000;   // OPEN: pump ON at 180 deg -> wait -> arm moves
const unsigned long OPEN_PUMP_OFF_MS = 2000;  // OPEN: arm at home -> wait -> pump OFF
const unsigned long VALVE_OPEN_MS   = 3000;   // RELEASE_VACUUM: valve open time
const unsigned long CLOSE_VALVE_MS   = 3000;  // CLOSE: at 180 deg, pump OFF + valve ON -> arm
                                              // waits this long, then goes home (valve stays ON
                                              // until the arm is home)
const unsigned long CLOSE_GRIP_MS    = 2000;  // CLOSE: wait after the gripper had to close
const unsigned long CLOSE_VACUUM_MS  = 2000;  // CLOSE: wait after the pump had to turn on
                                              // (both before the digital servo moves)

// --- relays ---
// Most relay modules switch ON when the input is LOW. If your pump runs
// at boot or the logic is reversed, change this to false.
const bool RELAY_ACTIVE_LOW = true;

// --- E-stop ---
// HIGH = the E-stop is pressed (12 V comes through the divider) -> stop
const int ESTOP_PRESSED_LEVEL = HIGH;

// --- ultrasonic sensors ---
const float DISH_PRESENT_CM = 5;        // closer than this = dish is there
const int   STABLE_READINGS = 3;          // same result this many times in a row
const unsigned long SENSOR_PERIOD_MS = 60;     // one sensor read every 60 ms (taking turns)
const unsigned long ECHO_TIMEOUT_US  = 25000;  // ~4 m, no echo after that

// which sensor watches the dish after RELEASE_VACUUM / RELEASE_GRIPPER
const int VACUUM_WATCH_SENSOR  = 1;
const int GRIPPER_WATCH_SENSOR = 2;

const unsigned long BAUD = 115200;


// ============================================================================
//  BLOCK 3 - STATE  (what the station knows about itself)
// ============================================================================
Servo digitalServo;
Servo sgServo;

int  dsPulse     = DS_HOME_US;       // where the digital servo is now (us)
int  sgPulse     = SG_STANDBY_US;    // where the SG90 is now (us)
bool pumpIsOn    = false;
bool valveIsOn   = false;
bool estopActive = false;
bool monitorOn   = false;            // live sensor print (MONITOR command)
bool busy          = false;          // a function or a manual move is running
bool stopRequested = false;          // STOP arrived while busy
const char *lidState = "CLOSED";     // OPEN | CLOSED | MOVING | STOPPED  (STATE: line)

// One ultrasonic sensor
struct DishSensor {
  const char *name;
  int   trigPin;
  int   echoPin;
  float lastCm;      // last distance, -1 = no echo
  bool  present;     // debounced result: is the dish there?
  bool  lastRaw;     // last single reading
  int   sameCount;   // how many readings in a row gave lastRaw
};
DishSensor sensors[2] = {
  {"Sensor 1", ULTRA1_TRIG, ULTRA1_ECHO, -1, false, false, 0},
  {"Sensor 2", ULTRA2_TRIG, ULTRA2_ECHO, -1, false, false, 0},
};

// "Dish taken out and put back" watcher (after the two RELEASE functions)
enum WatchStep { WATCH_OFF, WAIT_FOR_REMOVAL, WAIT_FOR_RETURN };
WatchStep vacuumWatch  = WATCH_OFF;
WatchStep gripperWatch = WATCH_OFF;

// One push button (debounced)
struct Button {
  int  pin;
  bool stablePressed;
  bool lastReading;
  unsigned long changedAt;
};
Button openButton  = {OPEN_BTN,  false, false, 0};
Button closeButton = {CLOSE_BTN, false, false, 0};

// Serial Monitor input
const uint8_t INPUT_MAX = 40;
char    inputLine[INPUT_MAX + 1];
uint8_t inputLen = 0;


// ============================================================================
//  BLOCK 4 - OUTPUTS: relays and LEDs
// ============================================================================
void setRelay(int pin, bool on) {
  bool level = RELAY_ACTIVE_LOW ? !on : on;
  digitalWrite(pin, level ? HIGH : LOW);
}

void setPump(bool on) {
  setRelay(PUMP_PIN, on);
  pumpIsOn = on;
  Serial.print(F("   pump  -> "));
  Serial.println(on ? F("ON") : F("OFF"));
}

void setValve(bool on) {
  setRelay(VALVE_PIN, on);
  valveIsOn = on;
  Serial.print(F("   valve -> "));
  Serial.println(on ? F("ON") : F("OFF"));
}

void setLeds(bool red, bool yellow, bool green) {
  digitalWrite(RED_LED,    red    ? HIGH : LOW);
  digitalWrite(YELLOW_LED, yellow ? HIGH : LOW);
  digitalWrite(GREEN_LED,  green  ? HIGH : LOW);
}

void blinkRed(int times) {
  for (int i = 0; i < times; i++) {
    setLeds(true, false, false);  delay(150);
    setLeds(false, false, false); delay(150);
  }
}


// ============================================================================
//  BLOCK 5 - E-STOP and safe waiting
// ============================================================================
bool estopPressed() {
  return digitalRead(ESTOP_PIN) == ESTOP_PRESSED_LEVEL;
}

void triggerEstop() {
  if (estopActive) return;
  estopActive = true;
  setPump(false);
  setValve(false);
  vacuumWatch  = WATCH_OFF;
  gripperWatch = WATCH_OFF;
  setLeds(true, false, false);
  Serial.println(F("ESTOP:ACTIVE"));
  Serial.println(F("   E-STOP pressed - everything stopped"));
}

// Call this inside every long step: false = stop the function now
// (E-stop pressed, or STOP sent from the interface / Serial Monitor).
bool safeToContinue() {
  if (busy) readSerial();            // lets STOP (and PING / STATUS) through mid-function
  if (estopPressed()) {
    triggerEstop();
    return false;
  }
  if (stopRequested) return false;
  return true;
}

// Like delay(), but stops at once when the E-stop is pressed.
bool waitMs(unsigned long ms) {
  unsigned long start = millis();
  while (millis() - start < ms) {
    if (!safeToContinue()) return false;
    delay(5);
  }
  return true;
}

// Same as waitMs, but prints the wait (used for the flow-chart delays).
bool pause(unsigned long ms) {
  Serial.print(F("   waiting "));
  Serial.print(ms / 1000.0, 1);
  Serial.println(F(" s"));
  return waitMs(ms);
}

// Delay(ms): waits ms milliseconds, like Arduino's delay(), but keeps
// checking the E-stop and STOP while it waits.
//   returns false = waited the full time      -> carry on
//   returns true  = interrupted (E-stop/STOP) -> stop the function
// Use it like:   if (Delay(CLOSE_VALVE_MS)) return false;
bool Delay(unsigned long ms) {
  return !pause(ms);
}


// ============================================================================
//  BLOCK 6 - SERVO MOVES
// ============================================================================
// Moves a servo gradually from 'current' to 'target' (both in us), a small
// step at a time - smooth like the calibration sketches, and the E-stop is
// checked between every step.
bool rampServo(Servo &servo, int &current, int target, int stepUs, unsigned long stepMs) {
  while (current != target) {
    if (!safeToContinue()) return false;
    if (current < target) current = min(current + stepUs, target);
    else                  current = max(current - stepUs, target);
    servo.writeMicroseconds(current);
    delay(stepMs);
  }
  return true;
}

void printMove(const __FlashStringHelper *name, int fromUs, int toUs) {
  Serial.print(F("   "));
  Serial.print(name);
  Serial.print(F(" "));
  Serial.print(fromUs);
  Serial.print(F(" -> "));
  Serial.print(toUs);
  Serial.println(F(" us"));
}

// Digital servo (270 deg) - e.g. moveDigitalServo(DS_CLOSE_US)
bool moveDigitalServo(int targetUs) {
  targetUs = constrain(targetUs, DS_LIMIT_MIN_US, DS_LIMIT_MAX_US);
  printMove(F("digital servo"), dsPulse, targetUs);
  return rampServo(digitalServo, dsPulse, targetUs, DS_PULSE_STEP, DS_STEP_MS);
}

// SG90 gripper - e.g. moveGripper(SG_HOLD_US)
bool moveGripper(int targetUs) {
  targetUs = constrain(targetUs, SG_LIMIT_MIN_US, SG_LIMIT_MAX_US);
  printMove(F("gripper (SG90)"), sgPulse, targetUs);
  return rampServo(sgServo, sgPulse, targetUs, SG_PULSE_STEP, SG_STEP_MS);
}


// ============================================================================
//  BLOCK 7 - ULTRASONIC SENSORS
// ============================================================================
float readDistanceCm(int trigPin, int echoPin) {
  digitalWrite(trigPin, LOW);
  delayMicroseconds(2);
  digitalWrite(trigPin, HIGH);       // 10 us pulse starts a measurement
  delayMicroseconds(10);
  digitalWrite(trigPin, LOW);

  unsigned long echoUs = pulseIn(echoPin, HIGH, ECHO_TIMEOUT_US);
  if (echoUs == 0) return -1;        // no echo = nothing in range
  return echoUs * 0.0343 / 2.0;      // speed of sound, there and back
}

// One reading. "present" only changes after STABLE_READINGS equal readings,
// so a single bad echo does not count as "dish taken out".
void updateSensor(DishSensor &s) {
  s.lastCm = readDistanceCm(s.trigPin, s.echoPin);
  bool raw = (s.lastCm > 0 && s.lastCm < DISH_PRESENT_CM);

  if (raw == s.lastRaw) {
    if (s.sameCount < STABLE_READINGS) s.sameCount++;
  } else {
    s.lastRaw   = raw;
    s.sameCount = 1;
  }

  if (s.sameCount >= STABLE_READINGS && raw != s.present) {
    s.present = raw;
    Serial.print(F("   "));
    Serial.print(s.name);
    Serial.println(raw ? F(": dish DETECTED") : F(": dish GONE"));
  }
}

// Read both sensors several times right now (used before CLOSE).
void refreshSensorsNow() {
  for (int i = 0; i < STABLE_READINGS; i++) {
    updateSensor(sensors[0]);
    delay(30);
    updateSensor(sensors[1]);
    delay(30);
  }
}

bool dishAt(int sensorNumber) {
  return sensors[sensorNumber - 1].present;
}

void printSensor(const DishSensor &s) {
  Serial.print(s.name);
  Serial.print(F(": "));
  if (s.lastCm < 0) Serial.print(F("no echo"));
  else { Serial.print(s.lastCm, 1); Serial.print(F(" cm")); }
  Serial.print(s.present ? F(" (dish)") : F(" (empty)"));
}


// ============================================================================
//  BLOCK 8 - MAIN FUNCTIONS  (one function per flow-chart box)
//  Each returns true when it finished, false when it was stopped or refused.
// ============================================================================
void printStep(int n, const __FlashStringHelper *text) {
  Serial.print(F("  step "));
  Serial.print(n);
  Serial.print(F(": "));
  Serial.println(text);
}

// ---- START POSITION CHECK ----------------------------------------------------
// Names of the known positions, for the messages
const __FlashStringHelper *dsName(int us) {
  if (us == DS_HOME_US)  return F("HOME");
  if (us == DS_CLOSE_US) return F("CLOSE");
  return F("a custom position");
}
const __FlashStringHelper *sgName(int us) {
  if (us == SG_STANDBY_US) return F("STANDBY");
  if (us == SG_HOLD_US)    return F("HOLD");
  if (us == SG_CENTER_US)  return F("CENTER");
  return F("a custom position");
}

// Are both servos where this function needs them? If not, move them there first.
// The servos have no position sensor, so this compares with the last position
// the Mega sent (dsPulse / sgPulse). That catches servos left elsewhere by a
// manual DS / SG test or by a function stopped with the E-stop.
// The digital servo goes first, so the arm is up before the gripper moves.
bool ensureStartPosition(int dsWanted, int sgWanted) {
  if (dsWanted != ANY) {
    if (dsPulse == dsWanted) {
      Serial.print(F("   digital servo at "));
      Serial.print(dsName(dsWanted));
      Serial.println(F(" - ok"));
    } else {
      Serial.print(F("   digital servo is at "));
      Serial.print(dsPulse);
      Serial.print(F(" us, not "));
      Serial.print(dsName(dsWanted));
      Serial.println(F(" - moving there first"));
      if (!moveDigitalServo(dsWanted)) return false;
    }
  }

  if (sgWanted != ANY) {
    if (sgPulse == sgWanted) {
      Serial.print(F("   gripper at "));
      Serial.print(sgName(sgWanted));
      Serial.println(F(" - ok"));
    } else {
      Serial.print(F("   gripper is at "));
      Serial.print(sgPulse);
      Serial.print(F(" us, not "));
      Serial.print(sgName(sgWanted));
      Serial.println(F(" - moving there first"));
      if (!moveGripper(sgWanted)) return false;
    }
  }
  return true;
}

// ---- OPEN ------------------------------------------------------------------
bool doOpen() {
  vacuumWatch  = WATCH_OFF;          // a new cycle starts: forget old watchers
  gripperWatch = WATCH_OFF;
  lidState = "MOVING";

  printStep(0, F("check start position (digital servo HOME, gripper STANDBY)"));
  if (!ensureStartPosition(OPEN_START_DS, OPEN_START_SG)) return false;

  printStep(1, F("gripper -> HOLD (grip the dish)"));
  if (!moveGripper(SG_HOLD_US)) return false;

  printStep(2, F("wait for the grip to settle"));
  if (!pause(GRIP_SETTLE_MS)) return false;

  printStep(3, F("digital servo: home -> close position"));
  if (!moveDigitalServo(DS_CLOSE_US)) return false;

  printStep(4, F("vacuum pump ON"));
  setPump(true);

  printStep(5, F("wait for the vacuum to build up"));
  if (!pause(VACUUM_BUILD_MS)) return false;

  printStep(6, F("digital servo: close position -> home (pump still ON)"));
  if (!moveDigitalServo(DS_HOME_US)) return false;

  printStep(7, F("arm is home - wait, then vacuum pump OFF"));
  if (!pause(OPEN_PUMP_OFF_MS)) return false;
  setPump(false);

  lidState = "OPEN";
  return true;
}

// ---- RELEASE VACUUM -----------------------------------------------------------
bool doReleaseVacuum() {
  printStep(0, F("check start position (digital servo HOME)"));
  if (!ensureStartPosition(RELVAC_START_DS, RELVAC_START_SG)) return false;

  printStep(1, F("vacuum pump OFF"));
  setPump(false);

  printStep(2, F("valve ON"));
  setValve(true);

  printStep(3, F("keep the valve open"));
  if (!pause(VALVE_OPEN_MS)) return false;

  printStep(4, F("valve OFF"));
  setValve(false);

  printStep(5, F("watching: take the dish out, put it back -> pump ON"));
  vacuumWatch = WAIT_FOR_REMOVAL;
  return true;
}

// ---- RELEASE GRIPPER -------------------------------------------------------
bool doReleaseGripper() {
  printStep(0, F("check start position (digital servo HOME)"));
  if (!ensureStartPosition(RELGRIP_START_DS, RELGRIP_START_SG)) return false;

  printStep(1, F("gripper -> STANDBY (open)"));
  if (!moveGripper(SG_STANDBY_US)) return false;

  printStep(2, F("watching: take the dish out, put it back -> gripper HOLD"));
  gripperWatch = WAIT_FOR_REMOVAL;
  return true;
}

// ---- CLOSE -----------------------------------------------------------------
bool doClose() {
  printStep(1, F("check: both sensors see the dish"));
  refreshSensorsNow();
  Serial.print(F("   "));  printSensor(sensors[0]);
  Serial.print(F("   ")); printSensor(sensors[1]);
  Serial.println();
  if (!dishAt(1) || !dishAt(2)) {
    Serial.println(F("   CLOSE refused - the dish is not seen by both sensors"));
    Serial.println(F("ERR:NO_DISH"));
    return false;
  }
  lidState = "MOVING";

  // checked AFTER the sensors: the gripper must not close on an empty holder.
  // If the gripper is in STANDBY (open), it is closed to HOLD here - before
  // the digital servo starts moving.
  printStep(2, F("check start position (digital servo HOME, gripper HOLD)"));
  bool gripperWasOpen = (sgPulse != CLOSE_START_SG);
  if (!ensureStartPosition(CLOSE_START_DS, CLOSE_START_SG)) return false;
  if (gripperWasOpen) {
    Serial.println(F("   gripper just closed - let it settle"));
    if (!pause(CLOSE_GRIP_MS)) return false;
  }

  printStep(3, F("check: vacuum pump ON (holds the lid)"));
  if (pumpIsOn) {
    Serial.println(F("   pump is ON - ok"));
  } else {
    Serial.println(F("   pump is OFF - turning it ON first"));
    setPump(true);
    if (!pause(CLOSE_VACUUM_MS)) return false;     // let the vacuum build up
  }

  printStep(4, F("digital servo: home -> close position (lid on the dish)"));
  if (!moveDigitalServo(DS_CLOSE_US-35)) return false;

  printStep(5, F("at 180 deg: vacuum pump OFF"));
  setPump(false);

  printStep(6, F("valve ON - release the vacuum, arm stays at 180 deg"));
  setValve(true);
  if (Delay(CLOSE_VALVE_MS)) return false;         // 3 s

  // the valve stays ON from here until the arm is home
  printStep(7, F("gripper -> STANDBY (open), valve still ON"));
  if (!moveGripper(SG_STANDBY_US)) return false;

  printStep(8, F("digital servo: close position -> home, valve still ON"));
  if (!moveDigitalServo(DS_HOME_US)) return false;

  printStep(9, F("arm is home - valve OFF"));
  setValve(false);

  lidState = "CLOSED";
  return true;
}

// Runs one main function with the start / end messages and the LEDs.
// Reply lines for the interface (gui.py):
//   OK:<NAME>    function started
//   DONE:<NAME>  function finished
//   FAIL:<NAME>  refused or stopped (the line before says why)
void runFunction(const __FlashStringHelper *name, bool (*steps)()) {
  if (estopActive) {
    Serial.println(F("ERR:ESTOP"));
    Serial.print(F("FAIL:"));
    Serial.println(name);
    return;
  }
  Serial.println();
  Serial.print(F("=== "));
  Serial.print(name);
  Serial.println(F(" ==="));
  Serial.print(F("OK:"));
  Serial.println(name);
  setLeds(false, true, false);       // yellow = busy

  bool wasBusy = busy;
  busy = true;
  stopRequested = false;

  bool finished = steps();

  busy = wasBusy;
  if (finished) {
    Serial.print(F("DONE:"));
  } else {
    if (valveIsOn) setValve(false);                  // never leave the valve open
    if (!strcmp(lidState, "MOVING")) lidState = "STOPPED";
    if (stopRequested) Serial.println(F("   stopped by STOP command"));
    if (!estopActive) blinkRed(3);
    Serial.print(F("FAIL:"));
  }
  stopRequested = false;
  Serial.println(name);
}


// ============================================================================
//  BLOCK 9 - WATCHERS  ("dish taken out, then put back")
// ============================================================================
void pumpBackOn()        { setPump(true); }
void gripperBackToHold() { moveGripper(SG_HOLD_US); }

void checkWatcher(WatchStep &watch, int sensorNumber,
                  const __FlashStringHelper *what, void (*action)()) {
  if (watch == WATCH_OFF) return;
  bool present = dishAt(sensorNumber);

  if (watch == WAIT_FOR_REMOVAL && !present) {
    watch = WAIT_FOR_RETURN;
    Serial.print(what);
    Serial.println(F(": dish taken out - waiting for it to come back"));
  } else if (watch == WAIT_FOR_RETURN && present) {
    watch = WATCH_OFF;
    Serial.print(what);
    Serial.println(F(": dish is back"));
    action();
  }
}


// ============================================================================
//  BLOCK 10 - PUSH BUTTONS
// ============================================================================
// true once, at the moment the button is pressed (after 40 ms of no bouncing)
bool buttonPressed(Button &b) {
  bool reading = (digitalRead(b.pin) == LOW);       // INPUT_PULLUP: pressed = LOW
  if (reading != b.lastReading) {
    b.lastReading = reading;
    b.changedAt   = millis();
  }
  if (millis() - b.changedAt > 40 && reading != b.stablePressed) {
    b.stablePressed = reading;
    return reading;
  }
  return false;
}


// ============================================================================
//  BLOCK 11 - STATUS, HELP and LED TEST
// ============================================================================
void printHelp() {
  Serial.println(F(""));
  Serial.println(F("---------------- COMMANDS ----------------"));
  Serial.println(F(" Full functions:"));
  Serial.println(F("   OPEN  CLOSE  RELEASE_VACUUM  RELEASE_GRIPPER"));
  Serial.println(F("   STOP      stops the running function or move"));
  Serial.println(F(" Single parts (test one block at a time):"));
  Serial.println(F("   PUMP ON | PUMP OFF       VALVE ON | VALVE OFF"));
  Serial.println(F("   SG HOLD | SG STANDBY | SG CENTER | SG <1000-2000 us>"));
  Serial.println(F("   DS HOME | DS CLOSE   | DS <544-2400 us>"));
  Serial.println(F("   LEDS                     (red, yellow, green test)"));
  Serial.println(F(" Information:"));
  Serial.println(F("   SENSORS   one reading of both ultrasonic sensors"));
  Serial.println(F("   MONITOR   live sensors / buttons / E-stop (on/off)"));
  Serial.println(F("   STATUS    everything the station knows"));
  Serial.println(F("   HELP      this list"));
  Serial.println(F("------------------------------------------"));
}

const __FlashStringHelper *watchText(WatchStep w) {
  if (w == WAIT_FOR_REMOVAL) return F("waiting for dish to be taken out");
  if (w == WAIT_FOR_RETURN)  return F("waiting for dish to come back");
  return F("off");
}

void printStatus() {
  Serial.println(F("------------- STATUS -------------"));
  Serial.print(F(" E-stop        : ")); Serial.println(estopActive ? F("ACTIVE") : F("ok"));
  Serial.print(F(" digital servo : ")); Serial.print(dsPulse);
  Serial.println(dsPulse == DS_HOME_US  ? F(" us (HOME)") :
                 dsPulse == DS_CLOSE_US ? F(" us (CLOSE, 180 deg)") : F(" us"));
  Serial.print(F(" gripper SG90  : ")); Serial.print(sgPulse);
  Serial.println(sgPulse == SG_HOLD_US    ? F(" us (HOLD)") :
                 sgPulse == SG_STANDBY_US ? F(" us (STANDBY)") : F(" us"));
  Serial.print(F(" pump          : ")); Serial.println(pumpIsOn  ? F("ON") : F("OFF"));
  Serial.print(F(" valve         : ")); Serial.println(valveIsOn ? F("ON") : F("OFF"));
  Serial.print(F(" "));  printSensor(sensors[0]); Serial.println();
  Serial.print(F(" "));  printSensor(sensors[1]); Serial.println();
  Serial.print(F(" vacuum watch  : ")); Serial.println(watchText(vacuumWatch));
  Serial.print(F(" gripper watch : ")); Serial.println(watchText(gripperWatch));
  Serial.println(F("----------------------------------"));
  Serial.print(F("STATE:"));                    // one-line summary for the interface
  Serial.println(estopActive ? "STOPPED" : lidState);
}

void printMonitorLine() {
  printSensor(sensors[0]);
  Serial.print(F(" | "));
  printSensor(sensors[1]);
  Serial.print(F(" | E-stop: "));
  Serial.print(estopPressed() ? F("PRESSED") : F("ok"));
  Serial.print(F(" | OPEN btn: "));
  Serial.print(digitalRead(OPEN_BTN) == LOW ? F("down") : F("up"));
  Serial.print(F(" | CLOSE btn: "));
  Serial.println(digitalRead(CLOSE_BTN) == LOW ? F("down") : F("up"));
}

void testLeds() {
  Serial.println(F("   LED test: red, yellow, green"));
  setLeds(true, false, false);  delay(600);
  setLeds(false, true, false);  delay(600);
  setLeds(false, false, true);  delay(600);
}


// ============================================================================
//  BLOCK 12 - SERIAL COMMANDS
// ============================================================================
bool isNumber(const char *s) {
  if (*s == '\0') return false;
  for (; *s; s++) if (!isDigit(*s)) return false;
  return true;
}

void handleCommand(char *cmd) {
  Serial.print(F("> "));
  Serial.println(cmd);

  // ---- always allowed (only read, never move) ----
  if (!strcmp(cmd, "HELP"))    { printHelp(); return; }
  if (!strcmp(cmd, "STATUS"))  { printStatus(); return; }
  if (!strcmp(cmd, "PING"))    { Serial.println(F("PONG")); return; }
  if (!strcmp(cmd, "SENSORS")) {
    refreshSensorsNow();
    printSensor(sensors[0]); Serial.print(F("   ")); printSensor(sensors[1]); Serial.println();
    return;
  }
  if (!strcmp(cmd, "MONITOR")) {
    monitorOn = !monitorOn;
    Serial.println(monitorOn ? F("   monitor ON (type MONITOR to stop)") : F("   monitor OFF"));
    return;
  }
  if (!strcmp(cmd, "STOP")) {                   // nothing is running right now
    Serial.println(F("OK:STOP"));
    return;
  }

  // ---- everything below moves or switches something ----
  if (estopActive) { Serial.println(F("ERR:ESTOP")); return; }

  busy = true;                       // from here on, STOP can interrupt the move
  stopRequested = false;
  handleMoveCommand(cmd);
  busy = false;
  stopRequested = false;
}

// A line that arrives WHILE a function is running: only STOP, PING and STATUS.
void handleBusyCommand(char *cmd) {
  if (!strcmp(cmd, "STOP")) {
    stopRequested = true;
    Serial.println(F("OK:STOP"));
  } else if (!strcmp(cmd, "PING")) {
    Serial.println(F("PONG"));
  } else if (!strcmp(cmd, "STATUS")) {
    printStatus();
  } else {
    Serial.print(F("ERR:BUSY "));
    Serial.println(cmd);
  }
}

// Commands that move or switch something (E-stop already checked).
void handleMoveCommand(char *cmd) {
  // full functions
  if (!strcmp(cmd, "OPEN"))            { runFunction(F("OPEN"), doOpen); return; }
  if (!strcmp(cmd, "CLOSE"))           { runFunction(F("CLOSE"), doClose); return; }
  if (!strcmp(cmd, "RELEASE_VACUUM"))  { runFunction(F("RELEASE_VACUUM"), doReleaseVacuum); return; }
  if (!strcmp(cmd, "RELEASE_GRIPPER")) { runFunction(F("RELEASE_GRIPPER"), doReleaseGripper); return; }

  // single parts
  if (!strcmp(cmd, "PUMP ON"))   { setPump(true);   return; }
  if (!strcmp(cmd, "PUMP OFF"))  { setPump(false);  return; }
  if (!strcmp(cmd, "VALVE ON"))  { setValve(true);  return; }
  if (!strcmp(cmd, "VALVE OFF")) { setValve(false); return; }
  if (!strcmp(cmd, "LEDS"))      { testLeds();      return; }

  if (!strncmp(cmd, "SG ", 3)) {
    const char *arg = cmd + 3;
    if      (!strcmp(arg, "HOLD"))    moveGripper(SG_HOLD_US);
    else if (!strcmp(arg, "STANDBY")) moveGripper(SG_STANDBY_US);
    else if (!strcmp(arg, "CENTER"))  moveGripper(SG_CENTER_US);
    else if (isNumber(arg))           moveGripper(atoi(arg));
    else Serial.println(F("   use: SG HOLD | SG STANDBY | SG CENTER | SG <1000-2000 us>"));
    return;
  }

  if (!strncmp(cmd, "DS ", 3)) {
    const char *arg = cmd + 3;
    if      (!strcmp(arg, "HOME"))  moveDigitalServo(DS_HOME_US);
    else if (!strcmp(arg, "CLOSE")) moveDigitalServo(DS_CLOSE_US);
    else if (isNumber(arg))         moveDigitalServo(atoi(arg));
    else Serial.println(F("   use: DS HOME | DS CLOSE | DS <544-2400 us>"));
    return;
  }

  Serial.println(F("   unknown command - type HELP"));
}

// Collect characters until Enter, then run the line as a command.
// Works from the Serial Monitor and from the interface (gui.py) alike.
void readSerial() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      // copy the line out first, so the buffer is free for the next one
      // (a running function keeps reading - that is how STOP gets through)
      while (inputLen > 0 && inputLine[inputLen - 1] == ' ') inputLen--;
      inputLine[inputLen] = '\0';
      char cmd[INPUT_MAX + 1];
      const char *start = inputLine;
      while (*start == ' ') start++;                 // trim leading spaces
      strcpy(cmd, start);
      inputLen = 0;

      if (*cmd == '\0') continue;
      if (busy) handleBusyCommand(cmd);
      else      handleCommand(cmd);
    } else if (inputLen < INPUT_MAX) {
      inputLine[inputLen++] = toupper(c);
    }
  }
}


// ============================================================================
//  BLOCK 13 - SETUP  (runs once at power-on)
// ============================================================================
void setup() {
  Serial.begin(BAUD);

  // relays OFF before the pins become outputs (no click / pump start at boot)
  setRelay(PUMP_PIN, false);
  setRelay(VALVE_PIN, false);
  pinMode(PUMP_PIN, OUTPUT);
  pinMode(VALVE_PIN, OUTPUT);

  pinMode(ESTOP_PIN, INPUT);              // driven by the 12 V -> 5 V divider
  pinMode(OPEN_BTN, INPUT_PULLUP);
  pinMode(CLOSE_BTN, INPUT_PULLUP);

  pinMode(ULTRA1_TRIG, OUTPUT);
  pinMode(ULTRA1_ECHO, INPUT);
  pinMode(ULTRA2_TRIG, OUTPUT);
  pinMode(ULTRA2_ECHO, INPUT);

  pinMode(RED_LED, OUTPUT);
  pinMode(YELLOW_LED, OUTPUT);
  pinMode(GREEN_LED, OUTPUT);

  // servos: set the start position BEFORE attach, so they do not jump
  digitalServo.writeMicroseconds(DS_HOME_US);
  digitalServo.attach(DIGITAL_SERVO_PIN, DS_LIMIT_MIN_US, DS_LIMIT_MAX_US);
  sgServo.writeMicroseconds(SG_STANDBY_US);
  sgServo.attach(SG_SERVO_PIN, SG_LIMIT_MIN_US, SG_LIMIT_MAX_US);

  delay(300);
  // kept short: the interface shows every line in its event log
  Serial.println();
  Serial.println(F("Petri dish station - servos HOME / STANDBY, pump + valve OFF"));
  Serial.println(F("Serial Monitor: type HELP for the command list"));
  Serial.println(F("READY"));
}


// ============================================================================
//  BLOCK 14 - LOOP  (runs over and over)
// ============================================================================
void loop() {
  // 1) E-stop - checked first, every time
  if (estopPressed()) {
    triggerEstop();
  } else if (estopActive) {
    estopActive = false;
    Serial.println(F("ESTOP:RELEASED"));
    Serial.println(F("   E-STOP released - ready again (nothing restarts by itself)"));
  }

  // 2) push buttons
  if (buttonPressed(openButton))  runFunction(F("OPEN"), doOpen);
  if (buttonPressed(closeButton)) runFunction(F("CLOSE"), doClose);

  // 3) commands from the Serial Monitor
  readSerial();

  // 4) ultrasonic sensors - one sensor per turn, so they do not hear each other
  static unsigned long lastSensorRead = 0;
  static int nextSensor = 0;
  if (millis() - lastSensorRead >= SENSOR_PERIOD_MS) {
    lastSensorRead = millis();
    updateSensor(sensors[nextSensor]);
    nextSensor = 1 - nextSensor;
  }

  // 5) watchers: dish taken out and put back?
  if (!estopActive) {
    checkWatcher(vacuumWatch,  VACUUM_WATCH_SENSOR,  F("vacuum watch"),  pumpBackOn);
    checkWatcher(gripperWatch, GRIPPER_WATCH_SENSOR, F("gripper watch"), gripperBackToHold);
  }

  // 6) live monitor print (MONITOR command)
  static unsigned long lastMonitor = 0;
  if (monitorOn && millis() - lastMonitor >= 500) {
    lastMonitor = millis();
    printMonitorLine();
  }

  // 7) LEDs: red = E-stop, green = ready, yellow blinking = watching the dish
  if (estopActive) {
    setLeds(true, false, false);
  } else {
    bool watching = (vacuumWatch != WATCH_OFF || gripperWatch != WATCH_OFF);
    bool blinkOn  = (millis() / 400) % 2;
    setLeds(false, watching && blinkOn, true);
  }
}
