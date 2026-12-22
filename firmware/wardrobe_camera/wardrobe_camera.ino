// XIAO ESP32-S3 Sense. Install Arduino-ESP32 board package; select XIAO_ESP32S3,
// enable PSRAM. Serial provisioning at 115200, no network credentials stored in code.
// Prototype: periodic snapshots to a trusted private LAN backend.
#include <WiFi.h>
#include <HTTPClient.h>
#include "esp_camera.h"
#include "esp_random.h"

String endpoint;
String readLine(const char *prompt) {
  Serial.println(prompt);
  while (!Serial.available()) delay(20);
  String s = Serial.readStringUntil('\n');
  s.trim();
  return s;
}
String captureId() {
  char buf[37];
  uint32_t a=esp_random(), b=esp_random(), c=esp_random(), d=esp_random();
  snprintf(buf,sizeof(buf),"%08lx-%04lx-4%03lx-%04lx-%04lx%08lx",
    (unsigned long)a,(unsigned long)(b>>16),(unsigned long)(b&0xfff),
    (unsigned long)((c>>16&0x3fff)|0x8000),(unsigned long)(c&0xffff),(unsigned long)d);
  return String(buf);
}
bool initCamera() {
  camera_config_t cfg = {};
  cfg.ledc_channel=LEDC_CHANNEL_0; cfg.ledc_timer=LEDC_TIMER_0;
  cfg.pin_d0=15; cfg.pin_d1=17; cfg.pin_d2=18; cfg.pin_d3=16;
  cfg.pin_d4=14; cfg.pin_d5=12; cfg.pin_d6=11; cfg.pin_d7=48;
  cfg.pin_xclk=10; cfg.pin_pclk=13; cfg.pin_vsync=38; cfg.pin_href=47;
  cfg.pin_sccb_sda=40; cfg.pin_sccb_scl=39; cfg.pin_pwdn=-1; cfg.pin_reset=-1;
  cfg.xclk_freq_hz=20000000; cfg.pixel_format=PIXFORMAT_JPEG;
  cfg.frame_size=FRAMESIZE_VGA; cfg.jpeg_quality=12; cfg.fb_count=1;
  cfg.fb_location=psramFound()?CAMERA_FB_IN_PSRAM:CAMERA_FB_IN_DRAM;
  cfg.grab_mode=CAMERA_GRAB_WHEN_EMPTY;
  return esp_camera_init(&cfg)==ESP_OK;
}
void setup() {
  Serial.begin(115200); delay(2000);
  if (!initCamera()) { Serial.println("Camera initialization failed"); while (true) delay(1000); }
  String ssid=readLine("Enter local Wi-Fi SSID:");
  String pass=readLine("Enter Wi-Fi password:");
  endpoint=readLine("Enter backend camera endpoint (http://LAN_IP:8000/api/camera/rail):");
  WiFi.persistent(false); WiFi.mode(WIFI_STA); WiFi.begin(ssid.c_str(),pass.c_str());
  pass=""; ssid="";
  WiFi.setAutoReconnect(true);
}
void loop() {
  if (WiFi.status()!=WL_CONNECTED) { delay(2000); return; }
  camera_fb_t *fb=esp_camera_fb_get();
  if (!fb) { Serial.println("Capture failed"); delay(2000); return; }
  String id=captureId();
  // Reuse the same ID/body for a retry, never enqueue duplicate frames.
  for (int attempt=0; attempt<2; ++attempt) {
    HTTPClient http; http.setTimeout(60000);
    if (http.begin(endpoint)) {
      http.addHeader("Content-Type","image/jpeg");
      http.addHeader("X-Capture-Id",id);
      int code=http.POST(fb->buf,fb->len); http.end();
      Serial.printf("Capture HTTP status: %d\n",code);
      if (code>=200 && code<300) break;
      if (code>=400 && code<500) break;
    }
    delay(2000);
  }
  esp_camera_fb_return(fb);
  delay(60000);
}
