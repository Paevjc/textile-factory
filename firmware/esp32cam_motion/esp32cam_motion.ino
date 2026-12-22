// AI Thinker ESP32-CAM with OV2640 and PSRAM, Arduino-ESP32 3.x.
// One camera monitors one area. This push sketch never runs a live viewer.
#include <WiFi.h>
#include "esp_camera.h"
#include "jpeg_decoder.h"
#include "camera_upload.h"
#include "motion.h"

static CameraTarget target;
static MotionDetector detector;

// Two retained JPEGs plus the camera's current buffer bound memory use.
// A third retained copy is unnecessary because uploads are synchronous.
constexpr size_t JPEG_LIMIT = 160 * 1024;
static uint8_t *before, *middle, *rgb;
static uint8_t gray[MotionDetector::PIXELS];
static size_t beforeSize = 0, middleSize = 0;

// Read one bounded line. Never echo secrets. Preserve Wi-Fi spaces.
static String readLine(const char *prompt, size_t limit) {
  while (true) {
    Serial.println(prompt);
    String value;
    while (true) {
      if (!Serial.available()) {
        delay(10);
        continue;
      }
      int c = Serial.read();
      if (c == '\n') break;
      if (c >= 0 && c != '\r' && value.length() <= limit) value += (char)c;
    }
    if (value.length() <= limit) return value;
    Serial.println("Input too long. Try again.");
  }
}

// Leave Wi-Fi and API credentials in RAM only. Use a trusted LAN and terminal.
static void provision() {
  String ssid;
  do {
    ssid = readLine("Wi-Fi SSID:", 32);
  } while (!ssid.length());
  String pass = readLine("Wi-Fi password:", 64);
  while (!parseEndpoint(readLine("Full HTTP camera events URL on a private IPv4 address:", 128), target)) {
    Serial.println("Use http://LAN_IP:PORT/api/camera/AREA_ID/events");
  }
  do {
    target.token = readLine("Area camera token (32+ URL-safe characters):", 256);
  } while (target.token.length() < 32 || !urlSafe(target.token));
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(ssid.c_str(), pass.c_str());
}

// These are the classic AI Thinker pins, not the XIAO ESP32-S3 pin map.
static bool initCamera() {
  camera_config_t cfg = {};
  cfg.ledc_channel = LEDC_CHANNEL_0;
  cfg.ledc_timer = LEDC_TIMER_0;
  cfg.pin_d0 = 5;   cfg.pin_d1 = 18; cfg.pin_d2 = 19; cfg.pin_d3 = 21;
  cfg.pin_d4 = 36;  cfg.pin_d5 = 39; cfg.pin_d6 = 34; cfg.pin_d7 = 35;
  cfg.pin_xclk = 0; cfg.pin_pclk = 22; cfg.pin_vsync = 25; cfg.pin_href = 23;
  cfg.pin_sccb_sda = 26; cfg.pin_sccb_scl = 27;
  cfg.pin_pwdn = 32; cfg.pin_reset = -1;
  cfg.xclk_freq_hz = 20000000;
  cfg.pixel_format = PIXFORMAT_JPEG;
  cfg.frame_size = FRAMESIZE_VGA;
  cfg.jpeg_quality = 12;
  cfg.fb_count = 1;
  cfg.fb_location = CAMERA_FB_IN_PSRAM;
  cfg.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  return esp_camera_init(&cfg) == ESP_OK;
}

// The only queued buffer can predate the check. Return it and wait for a
// frame whose first DMA timestamp is at or after the current sample request.
static int64_t frameUs(const camera_fb_t *fb) {
  return (int64_t)fb->timestamp.tv_sec * 1000000 + fb->timestamp.tv_usec;
}

static camera_fb_t *freshFrame() {
  int64_t requested = esp_timer_get_time();
  for (int attempt = 0; attempt < 3; ++attempt) {
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) return nullptr;
    if (frameUs(fb) >= requested && fb->format == PIXFORMAT_JPEG &&
        fb->width == 640 && fb->height == 480 && fb->len && fb->len <= JPEG_LIMIT) {
      return fb;
    }
    esp_camera_fb_return(fb);
  }
  return nullptr;
}

// Decode at one eighth resolution. Keep the source JPEG for selected frames.
static bool thumbnail(camera_fb_t *fb) {
  esp_jpeg_image_cfg_t cfg = {};
  esp_jpeg_image_output_t out = {};
  cfg.indata = fb->buf;
  cfg.indata_size = fb->len;
  cfg.outbuf = rgb;
  cfg.outbuf_size = 3 * MotionDetector::PIXELS;
  cfg.out_format = JPEG_IMAGE_FORMAT_RGB888;
  cfg.out_scale = JPEG_IMAGE_SCALE_1_8;
  if (esp_jpeg_decode(&cfg, &out) != ESP_OK || out.width != MotionDetector::WIDTH ||
      out.height != MotionDetector::HEIGHT || out.output_len != cfg.outbuf_size) return false;
  for (int i = 0; i < MotionDetector::PIXELS; ++i) {
    const uint8_t *p = rgb + 3 * i;
    gray[i] = (77 * p[0] + 150 * p[1] + 29 * p[2]) >> 8;
  }
  return true;
}

// Only an acknowledged batch can advance the original baseline.
static void processFrame(camera_fb_t *fb, uint32_t sampleMs) {
  switch (detector.sample(gray, sampleMs)) {
    case MotionDetector::BASELINE:
      memcpy(before, fb->buf, fb->len);
      beforeSize = fb->len;
      Serial.println("Baseline saved on device.");
      break;
    case MotionDetector::START:
      memcpy(middle, fb->buf, fb->len);
      middleSize = fb->len;
      break;
    case MotionDetector::DISCARD:
    case MotionDetector::PAUSED:
      middleSize = 0;
      break;
    case MotionDetector::UPLOAD: {
      Photo photos[] = {{before, beforeSize}, {middle, detector.includeMiddle() ? middleSize : 0},
                        {fb->buf, fb->len}};
      bool sent = deliverEvent(target, frameUs(fb), photos);
      detector.acknowledge(sent);
      if (sent) {
        memcpy(before, fb->buf, fb->len);
        beforeSize = fb->len;
      } else {
        Serial.println("Upload failed. Check the server, then send reset to start a new baseline.");
      }
      middleSize = 0;
      break;
    }
    case MotionDetector::NONE:
      break;
  }
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  if (psramFound()) {
    before = (uint8_t *)ps_malloc(JPEG_LIMIT);
    middle = (uint8_t *)ps_malloc(JPEG_LIMIT);
    rgb = (uint8_t *)ps_malloc(3 * MotionDetector::PIXELS);
  }
  if (!before || !middle || !rgb || !initCamera()) {
    Serial.println("Camera setup failed. Check AI Thinker pin mapping, PSRAM and power.");
    while (true) delay(1000);
  }
  provision();
  Serial.println("Waiting for Wi-Fi. Send reset after repositioning the camera.");
}

// A partial serial command must never block hands-free sampling.
static void pollReset() {
  static String command;
  while (Serial.available()) {
    int c = Serial.read();
    if (c == '\n') {
      if (command == "reset") {
        detector.reset();
        beforeSize = middleSize = 0;
      }
      command = "";
    } else if (c >= 0 && c != '\r' && command.length() < 6) {
      command += (char)c;
    }
  }
}

void loop() {
  pollReset();
  uint32_t now = millis();
  if (WiFi.status() != WL_CONNECTED || !detector.due(now)) {
    delay(10);
    return;
  }
  camera_fb_t *fb = freshFrame();
  if (fb && thumbnail(fb)) {
    processFrame(fb, now);
  } else {
    Serial.println("Fresh JPEG or thumbnail unavailable. Skipping sample.");
    delay(500);
  }
  if (fb) esp_camera_fb_return(fb);
}
