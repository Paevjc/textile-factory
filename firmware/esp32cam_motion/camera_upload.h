#pragma once

#include <WiFi.h>
#include "esp_random.h"
#include "esp_timer.h"

// Provision one endpoint in RAM. Never send a camera token to a DNS name,
// a public address, or a redirect. Use only on a trusted private LAN.
struct CameraTarget {
  IPAddress ip;
  uint16_t port = 80;
  String path;
  String token;
};

inline bool urlSafe(const String &value) {
  for (size_t i = 0; i < value.length(); ++i) {
    char c = value[i];
    if (!(isAlphaNumeric(c) || c == '-' || c == '_')) return false;
  }
  return true;
}

inline bool parseEndpoint(const String &url, CameraTarget &target) {
  if (!url.startsWith("http://") || !url.endsWith("/events")) return false;
  int slash = url.indexOf('/', 7);
  if (slash < 0) return false;
  String host = url.substring(7, slash);
  int colon = host.indexOf(':');
  long port = 80;
  if (colon >= 0) {
    String text = host.substring(colon + 1);
    if (!text.length() || text.length() > 5) return false;
    for (size_t i = 0; i < text.length(); ++i) if (!isDigit(text[i])) return false;
    port = text.toInt();
    host.remove(colon);
  }
  IPAddress ip;
  if (port < 1 || port > 65535 || !ip.fromString(host) || ip.toString() != host) return false;
  if (!(ip[0] == 10 || (ip[0] == 172 && ip[1] >= 16 && ip[1] <= 31) ||
        (ip[0] == 192 && ip[1] == 168))) return false;

  String path = url.substring(slash);
  const String prefix = "/api/camera/";
  if (!path.startsWith(prefix) || path.length() <= prefix.length() + 7) return false;
  String area = path.substring(prefix.length(), path.length() - 7);
  if (area.length() > 36 || !urlSafe(area)) return false;
  target.ip = ip;
  target.port = static_cast<uint16_t>(port);
  target.path = path;
  return true;
}

// Generate one UUID v4 per event, even when delivery needs multiple attempts.
inline String captureId() {
  uint32_t a = esp_random(), b = esp_random(), c = esp_random(), d = esp_random();
  char id[37];
  snprintf(id, sizeof(id), "%08lx-%04lx-4%03lx-%04lx-%04lx%08lx",
           (unsigned long)a, (unsigned long)(b >> 16), (unsigned long)(b & 0xfff),
           (unsigned long)(((c >> 16) & 0x3fff) | 0x8000),
           (unsigned long)(c & 0xffff), (unsigned long)d);
  return String(id);
}

// The three image pointers remain valid until the entire upload has finished.
struct Photo {
  const uint8_t *data;
  size_t size;
};

// Cloud analysis can take longer than the 65 s HTTPClient timeout limit.
// Read just the status line with a fixed overall deadline and bounded storage.
inline int responseStatus(WiFiClient &client) {
  uint32_t started = millis();
  char line[96] = {};
  size_t length = 0;
  while (millis() - started < 135000 && length < sizeof(line) - 1) {
    if (!client.available()) {
      if (!client.connected()) break;
      delay(20);
      continue;
    }
    int c = client.read();
    if (c < 0) break;
    if (c == '\n') {
      if (strncmp(line, "HTTP/1.1 ", 9) && strncmp(line, "HTTP/1.0 ", 9)) return 0;
      if (length < 12 || !isDigit(line[9]) || !isDigit(line[10]) || !isDigit(line[11])) return 0;
      if (line[12] != ' ' && line[12] != '\r') return 0;
      return atoi(line + 9);
    }
    line[length++] = (char)c;
  }
  return 0;
}

// Stream multipart sections from PSRAM rather than assembling another copy.
// A zero-length middle view is omitted. No connection is reused or redirected.
inline int sendEvent(const CameraTarget &target, const String &id, int64_t finalUs,
                     const Photo (&photos)[3]) {
  WiFiClient client;
  if (!client.connect(target.ip, target.port, 5000)) return 0;
  String boundary = "textile-" + id;
  String part[3];
  String finish = "--" + boundary + "--\r\n";
  size_t length = finish.length();
  const char *names[] = {"before", "during", "after"};
  for (int i = 0; i < 3; ++i) {
    if (!photos[i].size) continue;
    part[i] = "--" + boundary +
              "\r\nContent-Disposition: form-data; name=\"files\"; filename=\"" +
              names[i] + ".jpg\"\r\nContent-Type: image/jpeg\r\n\r\n";
    length += part[i].length() + photos[i].size + 2;
  }

  // Measure age from capture time, not the start of the latest attempt.
  int64_t age = (esp_timer_get_time() - finalUs) / 1000;
  if (age < 0 || age > 86400000) return 400;
  String headers = "POST " + target.path + " HTTP/1.1\r\nHost: " +
                   target.ip.toString() + ":" + String(target.port) +
                   "\r\nConnection: close\r\nContent-Type: multipart/form-data; boundary=" +
                   boundary + "\r\nContent-Length: " + String(length) +
                   "\r\nX-Capture-Id: " + id + "\r\nX-Camera-Token: " + target.token +
                   "\r\nX-Event-Age-Ms: " + String((uint32_t)age) + "\r\n\r\n";
  if (client.print(headers) != headers.length()) return 0;
  for (int i = 0; i < 3; ++i) {
    if (!photos[i].size) continue;
    if (client.print(part[i]) != part[i].length() ||
        client.write(photos[i].data, photos[i].size) != photos[i].size ||
        client.print("\r\n") != 2) return 0;
  }
  if (client.print(finish) != finish.length()) return 0;
  return responseStatus(client);
}

// Retry only transport failures, server timeouts or server-side errors.
// The ID, ordered JPEG bytes and final capture timestamp never change.
inline bool deliverEvent(const CameraTarget &target, int64_t finalUs, const Photo (&photos)[3]) {
  const String id = captureId();
  for (int attempt = 0; attempt < 3; ++attempt) {
    if (attempt > 0) delay(2000 * attempt);
    int status = WiFi.status() == WL_CONNECTED ? sendEvent(target, id, finalUs, photos) : 0;
    Serial.printf("Event attempt %d, HTTP status %d (0 = transport error)\n", attempt + 1, status);
    if (status == 200) return true;
    if (status && status != 408 && (status < 500 || status >= 600)) break;
  }
  return false;
}
