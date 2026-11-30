// PPE base station (bench build): ESP32 DevKit + Ra-02 (SX1278). Replaces lora_ra02_rx_web.ino.
//
// What it does (Software Design section 1 "Serial layer" and Technical Summary "Base"):
//   * Receives every LoRa frame, classifies it (length, CRC-8, MAC) and forwards ALL of them to the host as one JSON line on USB serial,
//     with base_verify = OK | BAD_LEN | BAD_CRC | BAD_MAC. The host verifies again and applies the roster and the rules.
//   * Sends a 1 Hz heartbeat JSON line.
//   * Sends the 13-byte CMAC-authenticated beacon every 4 s, and an ACK beacon after a critical frame (250 ms holdoff scaled for the SF,
//     at most one ACK beacon per second). heard_mask = nodes heard in the last 6 s; ack1..3 = low 8 bits of the last valid-MAC seq of nodes 1..3.
//   * Listen-before-talk before every send (one deferral, then 10 to 40 ms backoff).
//   * Reads the host's 1 Hz host_tick line. No tick for 5 s = LAPTOP OFFLINE: the LED blinks at 2 Hz (each valid frame flashes it).
//
// IMPORTANT: USB serial carries ONLY the JSON lines of the frozen ABI. Do not add Serial.print() debugging while the host is connected:
// the host would count every such line as a bad line (serial_bad_lines).
//
// Settings that must match the nodes: radio_config.h and secrets.h. Libraries: RadioLib 8.x. Board: ESP32 Dev Module.
#include <Arduino.h>
extern "C" {
#include "abi.h"
#include "frame.h"
}
#include "secrets.h"
#include "radio_common.h"

#define BASE_ID            1                 // host settings.json "base_id"
#define FW_TAG             "ppe-base-bench-0.1"   // reported in the heartbeat (printable ASCII, no spaces, 32 characters at most)
#define BASE_BAT_PCT       100               // USB powered. A real battery sense (design 2.9.4, GPIO35) goes here later.
#define HB_PERIOD_MS       1000UL            // heartbeat 1 Hz
#define HOST_TICK_TIMEOUT_MS 5000UL          // no host tick for 5 s = LAPTOP OFFLINE
#define BENCH_DEBUG        0                 // 1 = print the status of every beacon transmit as plain text (bench diagnosis only; the host expects JSON lines only). 0 for the host build.
#define BAD_FRAMES_PER_MIN 20                // diag_rate_limit_per_min: bad frames forwarded to the host per minute
#define MAX_FWD_BYTES      64                // longest raw_hex forwarded (a line must stay under 512 bytes; any length except 23 is BAD_LEN anyway)

// ---- counters (the heartbeat reports them; they count every received packet, forwarded or not) ----
static uint32_t rxOk, rxBadLen, rxBadCrc, rxBadMac, beaconTx;

// ---- per-node link memory for the beacon ----
static uint32_t lastHeardMs[8];              // index = node id 1..7 (bit 0 of heard_mask is unused)
static bool     everHeard[8];
static uint8_t  ackSeq[4];                   // index 1..3: low 8 bits of the last valid-MAC seq
static uint8_t  beaconSeq;

// ---- beacon scheduling ----
static uint32_t lastBeaconMs, nextBeaconMs;
static bool     ackPending;
static uint32_t ackDueMs;

// ---- host side ----
static uint32_t lastHostTickMs, lastHbMs, ledPulseUntil;
static bool     hostSeen;
static char     hostBuf[192];
static size_t   hostLen;
static bool     hostOverflow;

// ---- bad-frame rate limit (fixed one-minute window) ----
static uint32_t badWinStart;
static uint8_t  badInWin;

static inline bool timeReached(uint32_t now, uint32_t due) { return (int32_t)(now - due) >= 0; }

static bool badFrameAllowed(uint32_t now) {
  if ((uint32_t)(now - badWinStart) >= 60000UL) { badWinStart = now; badInWin = 0; }
  if (badInWin >= BAD_FRAMES_PER_MIN) return false;
  badInWin++;
  return true;
}

// ---- serial output: one JSON line per Serial.write, LF terminated ----
static void emitFrame(const uint8_t* d, size_t len, const char* verify, float rssi, float snr) {
  char line[400];
  int n = snprintf(line, sizeof line, "{\"v\":1,\"type\":\"frame\",\"base_id\":%u,\"uptime_ms\":%lu,\"rssi\":%.1f,\"snr\":%.1f,\"base_verify\":\"%s\",\"raw_hex\":\"",
                   (unsigned)BASE_ID, (unsigned long)millis(), (double)rssi, (double)snr, verify);
  size_t fwd = len > MAX_FWD_BYTES ? MAX_FWD_BYTES : len;
  for (size_t i = 0; i < fwd; i++) n += snprintf(line + n, sizeof line - n, "%02x", d[i]);
  n += snprintf(line + n, sizeof line - n, "\"}\n");
  Serial.write((const uint8_t*)line, (size_t)n);
}

static void emitHeartbeat() {
  char line[256];
  int n = snprintf(line, sizeof line,
                   "{\"v\":1,\"type\":\"hb\",\"base_id\":%u,\"uptime_ms\":%lu,\"bat_pct\":%u,\"rx_ok\":%lu,\"rx_bad_len\":%lu,\"rx_bad_crc\":%lu,\"rx_bad_mac\":%lu,\"beacon_tx\":%lu,\"fw\":\"%s\",\"abi\":%u}\n",
                   (unsigned)BASE_ID, (unsigned long)millis(), (unsigned)BASE_BAT_PCT, (unsigned long)rxOk, (unsigned long)rxBadLen,
                   (unsigned long)rxBadCrc, (unsigned long)rxBadMac, (unsigned long)beaconTx, FW_TAG, (unsigned)ABI_BEACON_ABI_VER);
  Serial.write((const uint8_t*)line, (size_t)n);
}

// ---- critical frame = node DANGER, man-down, MAYDAY or SCBA expired (design: acknowledged in the next beacon) ----
static bool isCritical(const frame_fields_t& f) {
  bool danger  = ((f.flags & ABI_FLAGS_NODE_LEVEL_MASK) >> ABI_FLAGS_NODE_LEVEL_SHIFT) == ABI_NODE_LEVEL_DANGER;
  bool mandown = (f.flags & ABI_FLAGS_MANDOWN_MASK) != 0;
  bool mayday  = (f.status4 & ABI_STATUS4_MAYDAY_MASK) != 0;
  bool scbaExp = (f.status3 & ABI_STATUS3_SCBA_EXPIRED_MASK) != 0;
  return danger || mandown || mayday || scbaExp;
}

static void scheduleAckBeacon(uint32_t now) {
  if (ackPending) return;                                   // later critical frames inside the holdoff share the same beacon
  uint32_t due = now + ACK_HOLDOFF_MS;
  uint32_t cool = lastBeaconMs + ACK_MIN_GAP_MS;            // pending_ack cooldown: at most one ACK beacon per second
  if (!timeReached(due, cool)) due = cool;
  ackPending = true; ackDueMs = due;
}

// ---- one received packet ----
static void handlePacket() {
  uint8_t buf[256];
  size_t len = radio.getPacketLength();                     // must be asked BEFORE readData (RadioLib)
  if (len > sizeof buf) len = sizeof buf;
  int st = (len > 0) ? radio.readData(buf, len) : RADIOLIB_ERR_NONE;
  float rssi = radio.getRSSI(), snr = radio.getSNR();
  uint32_t now = millis();

  if (len == 0 || (st != RADIOLIB_ERR_NONE && st != RADIOLIB_ERR_CRC_MISMATCH)) {   // nothing usable was read
    radio.startReceive(); return;
  }

  const char* verify = "OK";
  frame_fields_t f; uint8_t node = 0; bool ok = false;
  if (st == RADIOLIB_ERR_CRC_MISMATCH) {                    // PHY CRC failed: the bytes are not trustworthy; forward them as BAD_CRC
    verify = "BAD_CRC"; rxBadCrc++;
  } else {
    switch (frame_classify(buf, len, PPE_KEY, PPE_SYS_ID, &f, &node)) {
      case FRAME_OK:
      case FRAME_REJECT_ROSTER: verify = "OK"; ok = true; rxOk++; break;   // node id 0 passes CRC and MAC; the roster check is the host's job
      case FRAME_BAD_LEN: verify = "BAD_LEN"; rxBadLen++; break;
      case FRAME_BAD_CRC: verify = "BAD_CRC"; rxBadCrc++; break;
      case FRAME_BAD_MAC: verify = "BAD_MAC"; rxBadMac++; break;
      default:            verify = "BAD_MAC"; rxBadMac++; break;
    }
  }

  if (ok || badFrameAllowed(now)) emitFrame(buf, len, verify, rssi, snr);

  if (ok) {
    ledPulseUntil = now + 150;
    if (node >= 1 && node <= 7) { lastHeardMs[node] = now; everHeard[node] = true; }
    if (node >= 1 && node <= 3) ackSeq[node] = (uint8_t)(f.seq & 0xFF);     // only valid-MAC frames move an ACK byte
    if (isCritical(f)) scheduleAckBeacon(now);
  }
  radio.startReceive();
}

// ---- beacon ----
static uint8_t heardMask(uint32_t now) {
  uint8_t m = 0;
  for (uint8_t n = 1; n <= 7; n++) if (everHeard[n] && (uint32_t)(now - lastHeardMs[n]) <= HEARD_WINDOW_MS) m |= (uint8_t)(1u << n);
  return m;
}

static void sendBeacon() {
  ppeLbt(handlePacket);                                      // a frame handled while deferring is already in the ACK bytes below
  beacon_fields_t b;
  memset(&b, 0, sizeof b);
  b.sys_id = PPE_SYS_ID; b.base_id = BASE_ID; b.beacon_seq = beaconSeq++; b.abi_ver = ABI_BEACON_ABI_VER;
  b.heard_mask = heardMask(millis());
  b.ack1 = ackSeq[1]; b.ack2 = ackSeq[2]; b.ack3 = ackSeq[3];
  uint8_t out[ABI_BEACON_BYTES];
  beacon_pack(out, &b, PPE_KEY);
  int st = radio.transmit(out, sizeof out);                  // blocks for the airtime
  radio.startReceive();
  if (st == RADIOLIB_ERR_NONE) beaconTx++;
#if BENCH_DEBUG
  Serial.printf("beacon tx status %d\n", st);                // 0 = OK; -5 = TX timeout (DIO0 not reaching the ESP32?). Plain text: bench only.
#endif
  lastBeaconMs = millis();
  nextBeaconMs = lastBeaconMs + BEACON_PERIOD_MS;
  ackPending = false;
}

// ---- host to base: only host_tick is defined (1 Hz). Any other line is ignored. ----
static void pollHostSerial() {
  while (Serial.available() > 0) {
    int c = Serial.read();
    if (c < 0) break;
    if (c == '\n') {
      hostBuf[hostLen] = 0;
      if (!hostOverflow && strstr(hostBuf, "\"host_tick\"")) { lastHostTickMs = millis(); hostSeen = true; }
      hostLen = 0; hostOverflow = false;
    } else if (c != '\r') {
      if (hostLen < sizeof hostBuf - 1) hostBuf[hostLen++] = (char)c; else hostOverflow = true;
    }
  }
}

static void updateLed(uint32_t now) {
  if (ledPulseUntil && timeReached(now, ledPulseUntil)) ledPulseUntil = 0;
  bool hostOk = hostSeen && (uint32_t)(now - lastHostTickMs) < HOST_TICK_TIMEOUT_MS;
  bool on = (ledPulseUntil != 0) || (!hostOk && ((now / 250) % 2 == 0));    // LAPTOP OFFLINE: 2 Hz blink
  digitalWrite(LED_PIN, on ? HIGH : LOW);
}

void setup() {
  Serial.begin(115200);                                      // frozen ABI: 115200 baud, 8N1, LF terminated
  pinMode(LED_PIN, OUTPUT);
  delay(300);
  int16_t st = ppeRadioBegin();
  if (st != RADIOLIB_ERR_NONE) {
    // No JSON is sent: the host sees no heartbeat and raises BASE OFFLINE after 5 s, which is the truth. The text is for a person with a Serial Monitor.
    while (true) {
      Serial.printf("ppe_base: radio init FAILED, code %d (-2 = chip not found: check 3V3, GND, antenna and the NSS/RST/SCK/MISO/MOSI wires)\n", st);
      delay(2000);
    }
  }
  uint32_t now = millis();
  lastBeaconMs = now; nextBeaconMs = now + 1000;             // first beacon one second after boot, then every beacon_period_s
  lastHbMs = now; badWinStart = now;
}

void loop() {
  pollHostSerial();
  if (digitalRead(LORA_DIO0)) handlePacket();

  uint32_t now = millis();
  if (ackPending && timeReached(now, ackDueMs)) sendBeacon();
  else if (timeReached(now, nextBeaconMs)) sendBeacon();

  now = millis();
  if ((uint32_t)(now - lastHbMs) >= HB_PERIOD_MS) { lastHbMs = now; emitHeartbeat(); }
  updateLed(now);
}
