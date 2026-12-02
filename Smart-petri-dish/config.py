

# Authorised operators: employee ID -> display name
VALID_EMPLOYEES = {
    "EMP001": "Tech 1",
    "EMP002": "Tech 2",
    "EMP003": "Tech 3",
    "ADMIN": "Administrator",
}

# How many scans a label gets before the "not in database" error
MAX_ATTEMPTS = 2

# USB serial link to the Arduino Mega (must match BAUD / Serial.begin(...) in
# arduino_mega_firmware/arduino_mega_firmware.ino)
SERIAL_BAUD = 115200

# Automatic logout when nobody uses the station (requirement R6)
INACTIVITY_TIMEOUT_MIN = 0.5   # log the operator out after this many minutes without input
LOGOUT_WARNING_SEC = 10      # show the "Extend session" pop-up this many seconds before