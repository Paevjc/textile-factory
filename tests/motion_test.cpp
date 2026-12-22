// Host tests for the camera's local decision logic. All pixels are synthetic.
#include "../firmware/esp32cam_motion/motion.h"

#include <assert.h>
#include <stdio.h>

using Detector = MotionDetector;

// A textured background with a bright patch covering a chosen number of rows.
struct View {
  uint8_t gray[Detector::PIXELS];

  explicit View(int rows = 0) {
    for (int i = 0; i < Detector::PIXELS; ++i) {
      gray[i] = uint8_t(40 + i % 60 + (i < Detector::WIDTH * rows ? 80 : 0));
    }
  }
};

// No sample is needed between five-second checks. A global lighting change,
// small sensor noise and a tiny local difference should not start a burst.
void idleChecks() {
  Detector detector;
  View baseline, changed(10), light, noisy, small(1);
  assert(detector.sample(baseline.gray, 0) == Detector::BASELINE);
  assert(!detector.due(4999));
  assert(detector.sample(changed.gray, 4999) == Detector::NONE);
  for (int i = 0; i < Detector::PIXELS; ++i) {
    light.gray[i] += 65;
    noisy.gray[i] = uint8_t(noisy.gray[i] + (i % 2 ? 7 : -7));
  }
  assert(detector.sample(light.gray, 5000) == Detector::NONE);
  assert(detector.sample(noisy.gray, 10000) == Detector::NONE);
  assert(detector.sample(small.gray, 15000) == Detector::NONE);
  assert(!detector.active());
}

// Wait two seconds from the last significant movement. A second detector
// retains its own view and schedule, even as the first area starts uploading.
void changedRailAndQuietShelf() {
  Detector rail, shelf;
  View base, moving(8), after(14);
  assert(rail.sample(base.gray, 0) == Detector::BASELINE);
  assert(shelf.sample(after.gray, 0) == Detector::BASELINE);
  assert(rail.sample(moving.gray, 5000) == Detector::START);
  assert(shelf.sample(after.gray, 5000) == Detector::NONE);
  assert(rail.active() && !rail.due(5499) && rail.due(5500));
  assert(!shelf.due(5500));
  for (uint32_t t = 5500; t < 7500; t += 500) {
    assert(rail.sample(after.gray, t) == Detector::NONE);
  }
  assert(rail.sample(after.gray, 7500) == Detector::UPLOAD);
  assert(rail.includeMiddle());
  assert(!rail.due(15000));
  assert(rail.sample(base.gray, 15000) == Detector::NONE);
  assert(shelf.sample(after.gray, 15000) == Detector::NONE);
  rail.acknowledge(true);
  assert(rail.sample(after.gray, 15000) == Detector::NONE);
  assert(rail.sample(base.gray, 20000) == Detector::START);
}

// Returning to the starting view after browsing must not produce an upload.
void browsing() {
  Detector detector;
  View base, moving(16);
  assert(detector.sample(base.gray, 0) == Detector::BASELINE);
  assert(detector.sample(moving.gray, 5000) == Detector::START);
  for (uint32_t t = 5500; t < 7500; t += 500) {
    assert(detector.sample(base.gray, t) == Detector::NONE);
  }
  assert(detector.sample(base.gray, 7500) == Detector::DISCARD);
  assert(!detector.active() && detector.due(12500));
  assert(detector.sample(base.gray, 12500) == Detector::NONE);
}

// Simulate millis() wrapping mid-burst. A shirt has already moved at the
// first check, so the middle frame would just repeat the after view.
void failedDeliveryAndRollover() {
  Detector detector;
  View base, after(8);
  const uint32_t start = UINT32_MAX - 6000;
  assert(detector.sample(base.gray, start) == Detector::BASELINE);
  assert(detector.sample(after.gray, start + 5000) == Detector::START);
  for (uint32_t dt = 5500; dt < 7000; dt += 500) {
    assert(detector.sample(after.gray, start + dt) == Detector::NONE);
  }
  assert(detector.sample(after.gray, start + 7000) == Detector::UPLOAD);
  assert(!detector.includeMiddle());
  detector.acknowledge(false);
  assert(detector.paused() && !detector.due(900000));
  assert(detector.sample(after.gray, 900000) == Detector::NONE);
  detector.reset();
  assert(detector.sample(after.gray, 900001) == Detector::BASELINE);
}

// Never learn a covered lens as the baseline. An unsettled view must also
// leave the burst loop, then recover when the original view is visible again.
void blockedAndUnsettled() {
  Detector detector;
  View covered, base, moving(20);
  memset(covered.gray, 0, sizeof(covered.gray));
  assert(detector.sample(covered.gray, 0) == Detector::PAUSED);
  assert(!detector.due(14999));
  assert(detector.sample(base.gray, 15000) == Detector::BASELINE);
  assert(detector.sample(moving.gray, 20000) == Detector::START);
  assert(detector.sample(covered.gray, 20500) == Detector::PAUSED);
  assert(detector.sample(base.gray, 35500) == Detector::NONE);
  assert(!detector.paused());
  assert(detector.sample(moving.gray, 40500) == Detector::START);
  for (uint32_t t = 41000; t < 55500; t += 500) {
    assert(detector.sample(t % 1000 ? moving.gray : base.gray, t) == Detector::NONE);
  }
  assert(detector.sample(base.gray, 55500) == Detector::PAUSED);
  assert(!detector.due(70000));
  assert(detector.sample(base.gray, 70500) == Detector::NONE);
  assert(!detector.active() && !detector.paused());
}

int main() {
  idleChecks();
  changedRailAndQuietShelf();
  browsing();
  failedDeliveryAndRollover();
  blockedAndUnsettled();
  puts("5 synthetic motion detector tests passed");
}
