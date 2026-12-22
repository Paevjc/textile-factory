# Wardrobe camera integration

## Classic ESP32-CAM

A board marked ESP32-CAM on a CH340 USB serial carrier can use a different pin map from the XIAO ESP32-S3 Sense. A working COM port confirms serial access only. Check the processor, camera module and [Espressif camera pin definitions](https://github.com/espressif/arduino-esp32/blob/master/libraries/ESP32/examples/Camera/CameraWebServer/camera_pins.h) before selecting a board profile. Do not flash the XIAO sketch onto a classic ESP32-CAM.

The live viewer needs a compatible CameraWebServer running on the board. Verify a fresh JPEG and the stream independently. A list of stored photos does not confirm live capture. Preserve existing firmware and photos before replacing any installed program.

The [capture plan](../docs/CAMERA_CAPTURE_PLAN.md) describes a separate proposed mode that checks each area locally and uploads only selected scenes. The two examples below describe the existing XIAO integration.

## Option A — Live preview (recommended)

Use the official [Seeed camera streaming example](https://wiki.seeedstudio.com/xiao_esp32s3_camera_usage/#project-ii-video-streaming) for your camera and installed Arduino-ESP32 board package. Select XIAO ESP32S3, the correct XIAO camera pin map, PSRAM enabled and the actual USB serial port. Keep Wi-Fi provisioning details private and outside this repository. After upload, open Serial Monitor at 115200 baud and record the assigned IPv4 address. Confirm the camera web page works, then close it or stop the stream. The Textile Factory Scan tab connects to the standard `http://CAMERA_IP/capture` and `http://CAMERA_IP:81/stream` endpoints. Do not upload the periodic-push sketch when testing the live feed. No inbound connection to the PC is needed; use the default loopback backend.

Start with JPEG at VGA or QVGA if needed. Use a trusted LAN, no port forwarding, and avoid leaving the unauthenticated camera web server exposed. Camera fit, OV3660 sensor behavior, stream stability and hardware temperature must be checked on the physical device.

## Option B — Periodic push reference (not a live stream)

1. Connect the Sense camera extension and Wi-Fi antenna. Use a data-capable USB cable.
2. In Arduino IDE install the Espressif ESP32 board package, select XIAO ESP32S3 and enable PSRAM. Verify the camera board/pin mapping against the [Seeed camera guide](https://wiki.seeedstudio.com/xiao_esp32s3_camera_usage/).
3. Open `wardrobe_camera/wardrobe_camera.ino`; compile and upload. This sketch targets modern Arduino-ESP32 (3.x); build compatibility has not been verified here.
4. Start the Python backend on a trusted LAN. In the shell set TEXTILE_HOST to 0.0.0.0. Restrict inbound ports via the host firewall. Do not expose the backend on the internet.
5. Open the serial monitor at 115200 baud, newline enabled. Enter SSID, passphrase and the backend camera endpoint at the prompts. The values are runtime-only; use a trusted local console. No credentials go in the source. Choose a camera-visible area ID (default rail).
6. Watch serial HTTP status and the browser review screen. Each JPEG POST has a UUID and the server assigns first-receipt time. Repeat retries use the same ID.

The periodic capture proof of concept does not guarantee reliable before/during/after visibility. Test shirt removal from hanger, hanger removal, empty return, bulk return, browse without change, obstruction, and folded shelf movement on the actual wardrobe. Adjust angle, lighting and trigger before enabling unattended cloud usage. Use phone scans for hidden storage. Measure missed events, false updates, latency and cost. No production secrets provisioning, TLS, OTA or battery management is implemented.
