#pragma once

#include <stdint.h>
#include <string.h>

// One detector per fixed view. The sketch owns the JPEGs. Only small grayscale
// copies stay here, so a long burst cannot consume more memory.
class MotionDetector {
 public:
  enum { WIDTH = 80, HEIGHT = 60, PIXELS = WIDTH * HEIGHT };
  enum Decision { NONE, BASELINE, START, DISCARD, UPLOAD, PAUSED };

  bool active() const { return state == TRACKING; }
  bool paused() const { return state == COOLDOWN || state == FAILED; }
  bool includeMiddle() const { return state == AWAITING_ACK && useMiddle; }

  // Unsigned time differences keep working across the millis() rollover.
  bool due(uint32_t nowMs) const {
    if (state == AWAITING_ACK || state == FAILED) return false;
    if (state == COOLDOWN) return nowMs - lastSample >= 15000;
    return !hasBaseline || nowMs - lastSample >= (active() ? 500u : 5000u);
  }

  // Reset after repositioning the camera or explicitly restarting monitoring.
  void reset() {
    state = IDLE;
    hasBaseline = false;
  }

  // Call with one fresh 80x60 image. A START selects the optional movement
  // photo, while an UPLOAD selects the settled image at the end of the burst.
  Decision sample(const uint8_t *gray, uint32_t nowMs) {
    if (!due(nowMs)) return NONE;
    lastSample = nowMs;
    if (!usable(gray) || (active() && nowMs - started >= 15000)) {
      // A covered lens or continuous movement must not trigger repeated uploads.
      state = COOLDOWN;
      return PAUSED;
    }
    if (!hasBaseline) {
      memcpy(before, gray, PIXELS);
      hasBaseline = true;
      state = IDLE;
      return BASELINE;
    }
    if (!active()) {
      state = IDLE;
      if (!different(before, gray)) return NONE;
      memcpy(middle, gray, PIXELS);
      memcpy(settled, gray, PIXELS);
      started = stableSince = nowMs;
      state = TRACKING;
      return START;
    }

    // Compare with the start of the quiet period so slow motion accumulates.
    if (different(settled, gray)) {
      memcpy(settled, gray, PIXELS);
      stableSince = nowMs;
      return NONE;
    }
    if (nowMs - stableSince < 2000) return NONE;
    if (!different(before, gray)) {
      state = IDLE;
      return DISCARD;
    }

    useMiddle = different(middle, gray);
    memcpy(settled, gray, PIXELS);
    state = AWAITING_ACK;
    return UPLOAD;
  }

  // Keep the original baseline through all retries. After a final failure,
  // wait for an explicit restart instead of sending the event indefinitely.
  void acknowledge(bool success) {
    if (state != AWAITING_ACK) return;
    if (success) memcpy(before, settled, PIXELS);
    state = success ? IDLE : FAILED;
  }

 private:
  enum State { IDLE, TRACKING, AWAITING_ACK, COOLDOWN, FAILED };
  State state = IDLE;
  bool hasBaseline = false;
  bool useMiddle = false;
  uint32_t lastSample = 0, started = 0, stableSince = 0;
  uint8_t before[PIXELS], middle[PIXELS], settled[PIXELS];

  // Reject almost entirely black, blown out or textureless views. A partial
  // obstruction still needs the backend's evidence and review checks.
  static bool usable(const uint8_t *gray) {
    int visible = 0, low = 255, high = 0;
    for (int i = 0; i < PIXELS; ++i) {
      const int value = gray[i];
      if (value > 8 && value < 247) ++visible;
      if (value < low) low = value;
      if (value > high) high = value;
    }
    return visible >= PIXELS / 10 && high - low >= 12;
  }

  // A uniform brightness shift moves the median pixel difference. Count only
  // deviations from that shift. The 22-level and 3% cutoffs are starting
  // points for physical testing, independent of Astra's confidence threshold.
  static bool different(const uint8_t *a, const uint8_t *b) {
    uint16_t counts[511] = {};
    for (int i = 0; i < PIXELS; ++i) ++counts[b[i] - a[i] + 255];
    int median = 0, total = 0;
    for (; median < 511; ++median) {
      total += counts[median];
      if (total >= PIXELS / 2) break;
    }
    int changed = 0;
    for (int i = 0; i < 511; ++i) {
      if (i < median - 22 || i > median + 22) changed += counts[i];
    }
    return changed >= PIXELS * 3 / 100;
  }
};
