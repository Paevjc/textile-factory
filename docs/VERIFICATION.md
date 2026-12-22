# Baseline verification

Verified locally before repository push (Python 3.12):

- 18 automated tests passed: synthetic setup and rescan, duplicate prevention, rail removal and empty hanger, bulk return, hidden folded items, ambiguous counts and individual review, cross-area move, stale observations, delayed wear confirmation, independent favorites/calendar/history, retries, camera and phone HTTP ingestion, restart persistence, model confidence gate, malformed ranking fallback, unknown model ID rejection, and mock Astra structured response contract.
- Python byte-compilation, JavaScript syntax check, dependency consistency, and Git diff whitespace check passed.
- Real Uvicorn HTTP smoke test passed for health, app HTML/JS/CSS, OpenAPI, synthetic catalog, saved image serving and recommendations.
- Browser end-to-end interaction test could not run because Chromium's executable was absent; visual/interactive UI verification remains outstanding.
- Arduino CLI was unavailable; ESP32 sketch is an uncompiled integration reference. Physical XIAO connection and wardrobe views are untested.
- No actual cloud request or personal photos were used. The Astra transport is tested against a mocked response; live access, schema compatibility, confidence calibration, garment-level accuracy and cost remain outstanding.

Run the local application, use the synthetic demo, then test real photos with a privately configured authorized cloud account. Keep cloud automatic updates off until a held-out wardrobe trial establishes a threshold. Never commit runtime data or secrets.

## Live camera integration verification (v0.2)

- 28 automated Python tests passed (18 previous regression tests + 10 camera tests), including fragmented MJPEG parsing, frame size/header validation, private IP restrictions, no redirects, hidden areas, single-viewer cleanup, current-frame capture/retry, and explicit cloud-call gating.
- Node.js simulated DOM smoke test passed for startup, connect, preview, capture without interrupting preview, stop, restart, and navigation cleanup. Browser-level visual testing remains outstanding.
- Real Uvicorn HTTP smoke test with an injected simulated ESP32 transport passed: stream proxy, fresh frame status, snapshot while streaming, idempotent retry, stop and disconnect. The simulated camera received only the connection probe and one stream request.
- No physical camera, actual private wardrobe images, real IP configuration or live cloud account was used. Hardware verification is pending. Continuous motion-triggered capture remains disabled.

## Classic ESP32-CAM bench check

This check covers a classic ESP32-CAM on a CH340 serial carrier. It does not validate the XIAO reference firmware.

- The bootloader identified an original ESP32. Windows rejected a request to change the serial settings. The existing 115200 8N1 configuration worked.
- The installed firmware listed stored JPEGs but did not advertise a camera address or send a live JPEG during the serial observation. No stored photos were opened.
- A temporary RAM diagnostic used the AI Thinker camera pin assignments. The sensor returned the OV2640 identifiers `0x26` and `0x42`. The first DMA attempt returned no samples. Direct GPIO sampling at a slower sensor data clock returned two fresh JPEGs. Both decoded at 160 × 120 pixels in memory, one at 1,501 bytes and the other at 1,487 bytes. The test did not save or upload the frames. The board restarted into its original firmware.
- This verifies the camera sensor and a low-resolution capture path. Wi-Fi delivery, the live viewer, sustained timing, image quality for garment recognition and real Astra inference remain unverified.

### Image counts and area isolation

An additional local check used synthetic JPEGs, a temporary database and a mocked Astra transport. A setup photo created one reference garment. A rail event supplied three new images. The mock received five images because the adapter included a prior view and a catalog reference. The first shelf event supplied two images and the mock received three. The next rail request used the last rail image as its prior, even though the shelf was scanned more recently. Retrying a processed batch with the same ID, timestamp and bytes did not repeat inference.

The 28 existing Python tests, Python byte-compilation, JavaScript syntax check and simulated frontend camera test passed. These tests exercise existing behavior. The [automatic capture plan](CAMERA_CAPTURE_PLAN.md) still needs implementation and field testing.
