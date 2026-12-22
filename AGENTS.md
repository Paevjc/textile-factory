# Engineering instructions
- Maintain standalone project boundaries; never add personal details, real images, credentials, inventory databases or external project dependencies.
- Product priority: cloud GPT-6.3 Astra vision + structured action proposals, persistent inventory, review, outfit customizer, dated plans and confirmed wear history. Retain offline demo/manual mode for tests; no WAN calls during tests.
- Treat model results as untrusted; preserve chronology and keep wear, availability, location and calendar semantics separate. Never infer removal from absence alone.
- Default to localhost, no telemetry; enable cloud only explicitly at runtime. Test via synthetic fixtures and mock transport.
- Run the [offline checks](#offline-checks) before pushing. Document untested integrations and distinguish scripted fixtures from real detection.
- Live camera: only literal private IPv4 and fixed CameraWebServer ports. Never send live previews to the cloud or persist camera addresses; explicit snapshots reuse the existing capture pipeline.

## Local testing

Use `main` for the app, automatic camera firmware and tests. The local demo needs Git and Python 3.12. It works without a camera or API key. Node.js is only needed for the JavaScript checks.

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

1. Open [Textile Factory](http://127.0.0.1:8000). With an empty demo catalog, choose **Scan → Synthetic demonstration → setup**. Expect five garments in **Wardrobe**. For a fresh run, use a new empty data directory.
2. Use **Outfit builder** to save a top and bottom. Schedule the outfit in **Planner**. Check that planning leaves inventory and **History** unchanged.
3. In **Scan**, try **remove**, **return**, **empty-hanger** and **ambiguous**. Inspect **Wardrobe**, **Review** and **Today**. Only confirming an outfit should add wear history.
4. Try **+ Add clothes** with one non-personal front photo. No storage zones are required. Local colour matches require confirmation. Cloud recognition requires separate [runtime configuration](README.md#cloud-vision-primary-architecture).

Stop with Ctrl+C. Use the [camera setup](firmware/README.md#build-and-pair) for a physical trial.

### Offline checks

Run from the repository root with the virtual environment activated or its Python executable on PATH. No live camera or model calls are needed.

```sh
python -m unittest discover -s tests -v
python -m compileall -q textile tests
node --check static/app.js
node tests/frontend_camera.cjs
```

## Camera testing and handover

- Read [capture behavior](docs/CAMERA_CAPTURE_PLAN.md), [board setup](firmware/README.md) and [bench results](docs/VERIFICATION.md). The verified compile target for `firmware/esp32cam_motion` is `esp32:esp32:esp32cam` with Arduino-ESP32 3.3.13 and PSRAM.
- The bench board is a **classic ESP32-CAM**, OV2640, AI Thinker pin map, USB serial carrier. The RAM diagnostic decoded two fresh 160 × 120 JPEGs. The original program and stored photos remain on the board. Get the owner's go-ahead and preserve existing contents privately before writing flash. Do not open, copy into this repo or upload existing photos. The XIAO sketch targets a different board.
- Use a temporary data directory, offline mode, a trusted isolated LAN and non-personal test targets. Keep secrets out of chat, logs and commits. Local detector tests need no board. Create the ignored `artifacts/` directory, run `c++ -std=c++14 -Wall -Wextra tests/motion_test.cpp -o artifacts/motion_test` and execute the result.
- For a quick software check run `python -m unittest discover -s tests -p test_motion.py -v`. For a physical trial, set `TEXTILE_CAMERA_LAN=1` and `TEXTILE_DATA_DIR=artifacts/bench` before restarting the offline server. Keep the browser on loopback. In **Scan → Automatic cameras**, enable uploads for **Wardrobe**. Use **Add camera** for each additional view. Pair each board with its own URL and token. A server restart clears all pairings.
- Test the rail and a camera-visible folded shelf independently. Confirm idle checks every 5 s, 500 ms checks during movement and one 2–3 frame upload after 2 s of stability. Brief browsing, a returned view or a covered lens should produce no upload. Check that no other location receives the event. In **Review**, check that the image marked **Reference** isolates the correct garment before selecting **Learn this view**.
- Exercise a fast removal, an empty hanger, several returns together, obscured folded items, interrupted Wi-Fi and a repeated upload. A missing item alone must never mark it out. One capture ID should produce one processed batch. Only a user confirmation creates wear history.
- Record board profile, software versions, observed counts, timing, missed changes and failures in `docs/VERIFICATION.md`. Separate synthetic, physical and authorized cloud findings. Do not include addresses, tokens, pictures or actual wardrobe contents.
