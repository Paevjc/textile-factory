# Engineering instructions
- Maintain standalone project boundaries; never add personal details, real images, credentials, inventory databases or external project dependencies.
- Keep Outfit Builder, Wardrobe and Scan. Live tracking compares a baseline and settled change with Sol or Astra. Keep offline and manual modes available. Run tests without WAN calls.
- Treat model results as untrusted; preserve chronology and keep wear, availability, location and calendar semantics separate. Never infer removal from absence alone.
- Default to localhost, no telemetry; enable cloud only explicitly at runtime. Test via synthetic fixtures and mock transport.
- Run the [offline checks](#offline-checks) before pushing. Document untested integrations and distinguish scripted fixtures from real detection.
- Live camera: only literal private IPv4 and fixed CameraWebServer ports. Never send continuous previews to the cloud or persist camera addresses; explicitly armed monitoring sends only bounded settled event batches.

## Local testing

Use `main` for Sol and Astra camera testing. The local demo needs Git and Python 3.12. It works without a camera or API key. Node.js is only needed for the JavaScript checks.

### Get the code

For a new checkout, run these commands in PowerShell.

```powershell
git clone https://github.com/Paevjc/textile-factory.git
Set-Location textile-factory
```

For an existing checkout, first check `git status`. Preserve any work in progress. In a clean checkout, run the following from the repository root.

```powershell
git fetch origin
git switch main
git pull --ff-only origin main
```

### Install and run

Create the virtual environment once. Run the install command again when `requirements.txt` changes.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If Python 3.12 is managed by uv, use `uv venv --python 3.12 .venv` and `uv pip install --python .venv\Scripts\python.exe -r requirements.txt` instead. On macOS or Linux, use `python3.12 -m venv .venv` and `.venv/bin/python` for the install and launch commands.

Start the app with a separate demo catalog. Keep the terminal open while testing.

```powershell
$env:TEXTILE_MODE = "offline"
$env:TEXTILE_CAMERA_LAN = "0"
$env:TEXTILE_DATA_DIR = "artifacts/demo"
.\.venv\Scripts\python.exe -m textile
```

1. Open [Textile Factory](http://127.0.0.1:8000). In Wardrobe choose Load synthetic test shirts, or explicitly load the already approved five reference crops in an empty catalog.
2. Use Outfit Builder to mix and save available garments. Mark a garment unavailable/available from Wardrobe and verify builder excludes unavailable items.
3. In Scan connect to the existing CameraWebServer and preview. For recognition, restart the app with the [cloud settings](docs/CONTEXT.md#runtime-configuration-and-cost). Choose Sol or Astra in **Scan → Tracking model**, then **Start tracking** and confirm. Stop tracking before switching models.
4. Keep the reference images, runtime databases and API keys isolated; no real provider calls during automated tests.

Stop with Ctrl+C. For a physical trial, follow the [live comparison workflow](docs/CONTEXT.md#live-comparison-workflow). The existing CameraWebServer firmware can stay on the board.

### Offline checks

Run from the repository root with the virtual environment activated or its Python executable on PATH. No live camera or model calls are needed.

```sh
python -m unittest discover -s tests -v
python -m compileall -q textile tests
node --check static/app.js
node tests/frontend_camera.cjs
```

## Camera testing and handover

### Live CameraWebServer

- Check that **Baseline locked** persists through small handheld shifts. Covering the lens must pause detection. Return to the last view or use **Retake baseline** to reframe without a provider request. Check independent garment and change scores at the default 85% and an explicit session setting.
- Run `python -m unittest discover -s tests -p test_tracking.py -v` for the detector, provider mock and SQLite decisions. The frontend simulation covers Sol and Astra selection, consent, pairs, triplets and pending confirmations.
- For an authorized physical trial, follow [the current workflow](docs/CONTEXT.md#live-comparison-workflow). Use **Scan → Tracking model → Start tracking**. Check that a fast action shows two frames, a captured movement adds a third and a returned view makes no request. The live sampler runs at up to 4 Hz. It does not use the firmware timer below.
- Test an item taken out, the same item returned, similar garments and an empty hanger. Check **Wardrobe → Pending changes** for uncertain matches. Confirm or dismiss, then reload. Never infer wear. Test with the same framing and starting inventory for both models. Do not enable cloud calls during automated tests.

### Separate motion firmware

- Read [capture behavior](docs/CAMERA_CAPTURE_PLAN.md), [board setup](firmware/README.md) and [bench results](docs/VERIFICATION.md). The verified compile target for `firmware/esp32cam_motion` is `esp32:esp32:esp32cam` with Arduino-ESP32 3.3.13 and PSRAM.
- The bench board is a **classic ESP32-CAM**, OV2640, AI Thinker pin map, USB serial carrier. The RAM diagnostic decoded two fresh 160 × 120 JPEGs. The original program and stored photos remain on the board. Get the owner's go-ahead and preserve existing contents privately before writing flash. Do not open, copy into this repo or upload existing photos. The XIAO sketch targets a different board.
- Use a temporary data directory, offline mode, a trusted isolated LAN and non-personal test targets. Keep secrets out of chat, logs and commits. Local detector tests need no board. Create the ignored `artifacts/` directory, run `c++ -std=c++14 -Wall -Wextra tests/motion_test.cpp -o artifacts/motion_test` and execute the result.
- For a quick software check run `python -m unittest discover -s tests -p test_motion.py -v`. For a physical trial, set `TEXTILE_CAMERA_LAN=1` and `TEXTILE_DATA_DIR=artifacts/bench` before restarting the offline server. Keep the browser on loopback. The legacy motion firmware endpoint is retained, but pairing UI has been removed. For current hardware use the live CameraWebServer workflow in CONTEXT.md. A server restart clears all pairings.
- Test the rail and a camera-visible folded shelf independently. Confirm idle checks every 5 s, 500 ms checks during movement and one 2–3 frame upload after 2 s of stability. Brief browsing, a returned view or a covered lens should produce no upload. Check that no other location receives the event. Legacy review API behavior remains covered by tests; review is not part of the new UI.
- Exercise a fast removal, an empty hanger, several returns together, obscured folded items, interrupted Wi-Fi and a repeated upload. A missing item alone must never mark it out. One capture ID should produce one processed batch. Only a user confirmation creates wear history.
- Record board profile, software versions, observed counts, timing, missed changes and failures in `docs/VERIFICATION.md`. Separate synthetic, physical and authorized cloud findings. Do not include addresses, tokens, pictures or actual wardrobe contents.
