/*
 * RAK3172-T (RUI3 4.x) — Class C downlink-controlled gate opener
 * PB2: status LED  (blinking = joining, steady = joined)
 * PA0: relay drive
 *
 * Downlink commands (port UPLINK_PORT, byte 0 = command):
 *   0x01        PULSE        relay HIGH for RELAY_PULSE_MS then LOW (legacy behavior)
 *   0x02        ON           relay HIGH, held until told otherwise
 *   0x03        OFF          relay LOW, held
 *   0x04        TOGGLE       flips current held state
 *   0x05 <n>    PULSE_CUSTOM relay HIGH for n * 100 ms then LOW (n = byte 1, 1-255)
 *   0x10        STATUS       no relay action, triggers a status reply
 *
 * Ack uplink (port ACK_PORT), sent after a command finishes executing:
 *   0x01 = pulse done, 0x02 = ON done, 0x03 = OFF done, 0xFF = unknown/malformed cmd
 *
 * Status uplink (port STATUS_PORT), 7 bytes, sent in reply to STATUS:
 *   [0] relay state (0/1)  [1] pulse in progress (0/1)  [2] joined (0/1)
 *   [3..6] uptime in seconds, big-endian
 */

#define LED_PIN    PB2
#define RELAY_PIN  PA0

#define RELAY_PULSE_MS   1000
#define BLINK_MS         250
#define HEARTBEAT_MS     300000UL   // 5 min
#define UPLINK_PORT      2
#define ACK_PORT         10
#define STATUS_PORT      11

#define CMD_NONE          0x00
#define CMD_PULSE         0x01
#define CMD_ON            0x02
#define CMD_OFF           0x03
#define CMD_TOGGLE        0x04
#define CMD_PULSE_CUSTOM  0x05
#define CMD_STATUS        0x10

#define ACK_PULSE_DONE   0x01
#define ACK_ON_DONE      0x02
#define ACK_OFF_DONE     0x03
#define ACK_UNKNOWN_CMD  0xFF

#define LORA_BAND  4   // 4 = EU868

// OTAA credentials live in secrets.h, which is gitignored.
// Copy secrets.h.example to secrets.h and fill in this device's values.
#include "secrets.h"

volatile uint8_t pendingCmd = CMD_NONE;
volatile uint8_t pendingArg = 0;
volatile bool unknownCmd = false;

bool relayState = false;          // current relay pin level
bool pulseActive = false;
unsigned long pulseStartAt = 0;
unsigned long pulseDurationMs = 0;
uint8_t pulseAckCode = ACK_PULSE_DONE;

unsigned long lastBlink = 0;
unsigned long lastHeartbeat = 0;
bool ledState = false;

void sendAck(uint8_t code) {
  uint8_t payload[1] = { code };
  if (api.lorawan.send(sizeof(payload), payload, ACK_PORT, false, 0)) {
    Serial.printf("Ack 0x%02X sent\r\n", code);
  } else {
    Serial.println("Ack send failed");
  }
}

void recvCallback(SERVICE_LORA_RECEIVE_T *data) {
  Serial.printf("Downlink on port %d, RSSI %d, %d byte(s): ",
                data->Port, data->Rssi, data->BufferSize);
  for (int i = 0; i < data->BufferSize; i++) {
    Serial.printf("%02X", data->Buffer[i]);
  }
  Serial.println();

  if (data->Port == 0) {
    return;   // MAC-only frame from the network server, not an application command
  }

  if (data->BufferSize == 0) {
    unknownCmd = true;
    return;
  }

  uint8_t cmd = data->Buffer[0];
  switch (cmd) {
    case CMD_PULSE:
    case CMD_ON:
    case CMD_OFF:
    case CMD_TOGGLE:
    case CMD_STATUS:
      pendingCmd = cmd;
      pendingArg = 0;
      break;

    case CMD_PULSE_CUSTOM:
      if (data->BufferSize >= 2) {
        pendingCmd = cmd;
        pendingArg = data->Buffer[1];
      } else {
        unknownCmd = true;
      }
      break;

    default:
      unknownCmd = true;
      break;
  }
}

// Starts a timed relay pulse; completion (and its ack) is handled in loop().
void startPulse(unsigned long durationMs, unsigned long now, uint8_t ackCode) {
  digitalWrite(RELAY_PIN, HIGH);
  relayState = true;
  pulseActive = true;
  pulseStartAt = now;
  pulseDurationMs = durationMs;
  pulseAckCode = ackCode;
  Serial.printf("Relay pulse ON (%lu ms)\r\n", durationMs);
}

void sendStatus(unsigned long now) {
  bool joined = (api.lorawan.njs.get() == 1);
  uint32_t uptimeSec = now / 1000UL;
  uint8_t payload[7] = {
    (uint8_t)(relayState ? 0x01 : 0x00),
    (uint8_t)(pulseActive ? 0x01 : 0x00),
    (uint8_t)(joined ? 0x01 : 0x00),
    (uint8_t)(uptimeSec >> 24),
    (uint8_t)(uptimeSec >> 16),
    (uint8_t)(uptimeSec >> 8),
    (uint8_t)(uptimeSec)
  };
  if (api.lorawan.send(sizeof(payload), payload, STATUS_PORT, false, 0)) {
    Serial.println("Status sent");
  } else {
    Serial.println("Status send failed");
  }
}

void handleCommand(uint8_t cmd, uint8_t arg, unsigned long now) {
  switch (cmd) {
    case CMD_PULSE:
      startPulse(RELAY_PULSE_MS, now, ACK_PULSE_DONE);
      break;

    case CMD_PULSE_CUSTOM: {
      unsigned long ms = (unsigned long)arg * 100UL;
      if (ms == 0) {
        sendAck(ACK_UNKNOWN_CMD);
        break;
      }
      startPulse(ms, now, ACK_PULSE_DONE);
      break;
    }

    case CMD_ON:
      pulseActive = false;
      digitalWrite(RELAY_PIN, HIGH);
      relayState = true;
      Serial.println("Relay ON (held)");
      sendAck(ACK_ON_DONE);
      break;

    case CMD_OFF:
      pulseActive = false;
      digitalWrite(RELAY_PIN, LOW);
      relayState = false;
      Serial.println("Relay OFF (held)");
      sendAck(ACK_OFF_DONE);
      break;

    case CMD_TOGGLE:
      pulseActive = false;
      relayState = !relayState;
      digitalWrite(RELAY_PIN, relayState ? HIGH : LOW);
      Serial.printf("Relay toggled -> %s\r\n", relayState ? "ON" : "OFF");
      sendAck(relayState ? ACK_ON_DONE : ACK_OFF_DONE);
      break;

    case CMD_STATUS:
      sendStatus(now);
      break;
  }
}

void joinCallback(int32_t status) {
  if (status == 0) {
    Serial.println("Network joined.");
  } else {
    Serial.printf("Join failed (%ld), retrying...\r\n", status);
    api.lorawan.join();
  }
}

void setup() {
  Serial.begin(115200);
  delay(2000);

  pinMode(LED_PIN, OUTPUT);
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);
  digitalWrite(RELAY_PIN, LOW);

  Serial.println("RAK3172-T Class C gate opener starting");

  if (api.lorawan.nwm.get() != 1) {
    Serial.println("Switching to LoRaWAN mode, rebooting...");
    api.lorawan.nwm.set();
    api.system.reboot();
  }

  api.lorawan.band.set(LORA_BAND);
  api.lorawan.njm.set(1);                    // OTAA
  api.lorawan.deui.set(node_deveui, 8);
  api.lorawan.appeui.set(node_appeui, 8);
  api.lorawan.appkey.set(node_appkey, 16);
  api.lorawan.adr.set(true);
  api.lorawan.deviceClass.set(2);            // Class C

  api.lorawan.registerRecvCallback(recvCallback);
  api.lorawan.registerJoinCallback(joinCallback);

  Serial.println("Joining...");
  api.lorawan.join();
}

void loop() {
  unsigned long now = millis();
  bool joined = (api.lorawan.njs.get() == 1);

  // --- status LED ---
  if (joined) {
    digitalWrite(LED_PIN, HIGH);
  } else if (now - lastBlink >= BLINK_MS) {
    lastBlink = now;
    ledState = !ledState;
    digitalWrite(LED_PIN, ledState);
  }

  // --- unknown command: report it ---
  if (unknownCmd) {
    unknownCmd = false;
    sendAck(ACK_UNKNOWN_CMD);
  }

  // --- dispatch pending command ---
  if (pendingCmd != CMD_NONE) {
    uint8_t cmd = pendingCmd;
    uint8_t arg = pendingArg;
    pendingCmd = CMD_NONE;
    handleCommand(cmd, arg, now);
  }

  // --- timed pulse completion ---
  if (pulseActive && now - pulseStartAt >= pulseDurationMs) {
    digitalWrite(RELAY_PIN, LOW);
    relayState = false;
    pulseActive = false;
    Serial.println("Relay pulse OFF");
    sendAck(pulseAckCode);   // confirm execution only after the pulse completed
  }

  // --- heartbeat uplink ---
  if (joined && (lastHeartbeat == 0 || now - lastHeartbeat >= HEARTBEAT_MS)) {
    lastHeartbeat = now;
    uint8_t payload[1] = { 0x00 };
    api.lorawan.send(sizeof(payload), payload, UPLINK_PORT, false, 0);
  }

  delay(10);
}
