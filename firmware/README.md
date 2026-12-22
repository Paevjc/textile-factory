# Wardrobe camera integration

## Classic ESP32-CAM

Use [esp32cam_motion](esp32cam_motion/esp32cam_motion.ino) for one fixed area per camera. This targets a classic ESP32, AI Thinker pin map, OV2640 and PSRAM. Confirm the [camera pin definitions](https://github.com/espressif/arduino-esp32/blob/master/libraries/ESP32/examples/Camera/CameraWebServer/camera_pins.h) on other boards. The sketch sends change events and has no streaming endpoint. Keep the app's manual live viewer disconnected for this board.

**Preserve the board first.** The bench board contains an existing program and stored photos. Compilation requires no device. Before uploading firmware, obtain the owner's approval and preserve existing data privately. The [sensor check](../docs/VERIFICATION.md) left the original program installed. Use a non-personal test target for a first run.

### Build and pair

1. Use Arduino-ESP32 3.3.13 and the **AI Thinker ESP32-CAM** profile with PSRAM. Open the sketch in Arduino IDE or compile from a checkout path without apostrophes using `arduino-cli compile --fqbn esp32:esp32:esp32cam firmware/esp32cam_motion`. After preserving existing contents, upload to the correct board and port with the IDE.
2. Start the [Python app](../README.md#quick-start-no-hardware-no-credentials) in a fresh terminal on a trusted isolated LAN. Use the following PowerShell settings to run offline with a separate local test database. Camera LAN mode accepts only paired event uploads from other machines. Keep the port off the public internet. HTTP carries images and pairing tokens in clear text.

   ```powershell
   $env:TEXTILE_MODE = "offline"
   $env:TEXTILE_CAMERA_LAN = "1"
   $env:TEXTILE_DATA_DIR = "artifacts/bench"
   python -m textile
   ```

3. On the server computer open [the local app](http://127.0.0.1:8000). Aim each device at a steady view in even lighting, away from people and mirrors. The same view can include hanging and folded items.
4. In **Scan → Automatic cameras**, choose **Enable uploads** for **Wardrobe**. Replace `<LAN-IP>` in the displayed URL with the **server computer's private IPv4 address**. Keep the port and path, including `/events`. The token is displayed once. For a second device choose **Add camera** and use its own URL and token. Each camera compares only its own frames. A camera name does not determine how clothes are stored.
5. In a private 115200 baud serial console with newline enabled, enter four lines in order at the prompts. Enter the Wi-Fi name, Wi-Fi password, complete HTTP upload URL and area token. Use a 2.4 GHz network reachable from the server. Never include the token in the URL, source, logs or screenshots. Choose **Hide token** after copying it.
6. Wait for `Baseline saved on device.` Leave the target still, then move it and wait at least seven seconds. Check the serial HTTP status and **Refresh cameras**. A successful delivery returns 200. Open **Review** to compare Before, optional Movement and After offline. An enabled area indicates permission to upload, not a live connection.

### What to test

- [Capture timing](../docs/CAMERA_CAPTURE_PLAN.md) uses VGA JPEGs and an 80 × 60 local grayscale comparison. A significant change starts a 500 ms sampling loop. Two stable seconds finish it. A covered lens or 15 seconds of continuous movement causes a 15-second pause. The detector compares again with its original baseline.
- The device keeps one event in RAM. Uploading and waiting for the response pause sampling. Transient failures get up to three attempts total with the same UUID and images. A response can take up to 135 seconds per attempt. HTTP 403 usually means the area or token needs checking. HTTP 502 indicates analysis failed. A prolonged outage or reboot can lose changes.
- Send `reset` over serial after moving the camera or after a final failed delivery. This discards the old comparison and learns a fresh baseline. Check the last event and reconcile any missed changes manually first. Restart the board to enter new credentials. A backend restart clears every pairing, so re-enable each area and enter its new token on the corresponding board.
- The first local baseline does not enroll garments. Start with one full-item photo per garment. If a hand blocks the change or something stays hidden under a stack, use manual review or a phone scan. Keep cloud mode off for automated tests. See [handover](../AGENTS.md#camera-testing-and-handover) for the test matrix.

## XIAO ESP32-S3 Sense alternatives

## Option A — Live preview (recommended)

Use the official [Seeed camera streaming example](https://wiki.seeedstudio.com/xiao_esp32s3_camera_usage/#project-ii-video-streaming) for your camera and installed Arduino-ESP32 board package. Select XIAO ESP32S3, the correct XIAO camera pin map, PSRAM enabled and the actual USB serial port. Keep Wi-Fi provisioning details private and outside this repository. After upload, open Serial Monitor at 115200 baud and record the assigned IPv4 address. Confirm the camera web page works, then close it or stop the stream. The Textile Factory Scan tab connects to the standard `http://CAMERA_IP/capture` and `http://CAMERA_IP:81/stream` endpoints. Do not upload the periodic-push sketch when testing the live feed. No inbound connection to the PC is needed; use the default loopback backend.

Start with JPEG at VGA or QVGA if needed. Use a trusted LAN, no port forwarding, and avoid leaving the unauthenticated camera web server exposed. Camera fit, OV3660 sensor behavior, stream stability and hardware temperature must be checked on the physical device.

## Option B — Periodic push reference (not a live stream)

1. Connect the Sense camera extension and Wi-Fi antenna. Use a data-capable USB cable.
2. In Arduino IDE install the Espressif ESP32 board package, select XIAO ESP32S3 and enable PSRAM. Verify the camera board/pin mapping against the [Seeed camera guide](https://wiki.seeedstudio.com/xiao_esp32s3_camera_usage/).
3. Open `wardrobe_camera/wardrobe_camera.ino`; compile and upload. This sketch targets modern Arduino-ESP32 (3.x); build compatibility has not been verified here.
4. Start the Python backend on a trusted LAN. In the shell set TEXTILE_HOST to 0.0.0.0. Restrict inbound ports via the host firewall. Do not expose the backend on the internet.
5. Open the serial monitor at 115200 baud, newline enabled. Enter SSID, passphrase and the backend camera endpoint at the prompts. The values are runtime-only; use a trusted local console. No credentials go in the source. Use `http://LAN_IP:8000/api/camera` without an area ID for automatic scene handling.
6. Watch serial HTTP status and the browser review screen. Each JPEG POST has a UUID and the server assigns first-receipt time. Repeat retries use the same ID.

The periodic capture proof of concept does not guarantee reliable before/during/after visibility. Test shirt removal from hanger, hanger removal, empty return, bulk return, browse without change, obstruction, and folded shelf movement on the actual wardrobe. Adjust angle, lighting and trigger before enabling unattended cloud usage. Use phone scans for hidden storage. Measure missed events, false updates, latency and cost. No production secrets provisioning, TLS, OTA or battery management is implemented.
