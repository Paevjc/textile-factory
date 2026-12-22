# Engineering instructions
- Maintain standalone project boundaries; never add personal details, real images, credentials, inventory databases or external project dependencies.
- Product priority: cloud GPT-6.3 Astra vision + structured action proposals, persistent inventory, review, outfit customizer, dated plans and confirmed wear history. Retain offline demo/manual mode for tests; no WAN calls during tests.
- Treat model results as untrusted; preserve chronology and keep wear, availability, location and calendar semantics separate. Never infer removal from absence alone.
- Default to localhost, no telemetry; enable cloud only explicitly at runtime. Test via synthetic fixtures and mock transport.
- Run `python -m unittest discover -s tests -v`,  `python -m compileall -q textile tests`, `node --check static/app.js` and `node tests/frontend_camera.cjs` before pushing. Document untested integrations; do not claim real detection from scripted fixtures.

- Live camera: only literal private IPv4 and fixed CameraWebServer ports. Never send live previews to the cloud or persist camera addresses; explicit snapshots reuse the existing capture pipeline.

## Camera testing and handover

- Use the latest `codex/wardrobe-camera-plan` for the hardware trial. Read [capture behavior](docs/CAMERA_CAPTURE_PLAN.md), [board setup](firmware/README.md) and [bench results](docs/VERIFICATION.md). The verified compile target for `firmware/esp32cam_motion` is `esp32:esp32:esp32cam` with Arduino-ESP32 3.3.13 and PSRAM.
- The bench board is a **classic ESP32-CAM**, OV2640, AI Thinker pin map, USB serial carrier. The RAM diagnostic decoded two fresh 160 × 120 JPEGs. The original program and stored photos remain on the board. Get the owner's go-ahead and preserve existing contents privately before writing flash. Do not open, copy into this repo or upload existing photos. The XIAO sketch targets a different board.
- Use a temporary data directory, offline mode, a trusted isolated LAN and non-personal test targets. Keep secrets out of chat, logs and commits. Local detector tests need no board. Create the ignored `artifacts/` directory, run `c++ -std=c++14 -Wall -Wextra tests/motion_test.cpp -o artifacts/motion_test` and execute the result.
- For a quick software check run `python -m unittest discover -s tests -p test_motion.py -v`. For the physical test set `TEXTILE_CAMERA_LAN=1` before starting `python -m textile`. Keep the browser on loopback. Use **+ Add clothes** to enroll a single front photo, then **Scan → Automatic cameras**. Restarting the app clears the tokens. Keep one camera per area.
- Test the rail and a camera-visible folded shelf independently. Confirm idle checks every 5 s, 500 ms checks during movement and one 2–3 frame upload after 2 s of stability. Brief browsing, a returned view or a covered lens should produce no upload. Check that no other location receives the event. In **Review**, check that the image marked **Reference** isolates the correct garment before selecting **Learn this view**.
- Exercise a fast removal, an empty hanger, several returns together, obscured folded items, interrupted Wi-Fi and a repeated upload. A missing item alone must never mark it out. One capture ID should produce one processed batch. Only a user confirmation creates wear history.
- Record board profile, software versions, observed counts, timing, missed changes and failures in `docs/VERIFICATION.md`. Separate synthetic, physical and authorized cloud findings. Do not include addresses, tokens, pictures or actual wardrobe contents.
