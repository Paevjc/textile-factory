# Textile Factory

A single-user wardrobe tracker and outfit customizer. It tracks hanging/folded garments, reviews uncertain visual matches, and separates inventory events from confirmed outfits and future plans.

## Quick start (no hardware, no credentials)

Python 3.12; dependencies are pinned to the versions used for baseline verification.

```bash
python -m venv .venv
# Activate the environment for your platform.
python -m pip install -r requirements.txt
python -m textile
```

Open http://127.0.0.1:8000. In **Scan**, run the synthetic **setup** scenario (empty catalog only); then try rescan, remove, empty-hanger, return, and ambiguous. Browse the catalog, confirm an outfit, save a favorite and schedule it. The synthetic scenarios supply scripted model proposals, **not image detection**. Actual photos uploaded offline are queued for manual review. API docs: http://127.0.0.1:8000/docs.

Run tests: `python -m unittest discover -s tests -v`. Run the simulated frontend camera smoke test with Node.js: `node tests/frontend_camera.cjs`.

## Cloud vision (primary architecture)

The product specification prioritizes cloud-based GPT-6.3 Astra for vision and outfit ranking. The earlier offline design is retained only as a development mode and optional future deployment strategy. No cloud request is made by default. Cloud mode explicitly sends selected captures, prior frames, relevant garment reference crops and unresolved sighting context to the OpenAI Responses API. The application requests `store:false`; this is not a guarantee of zero provider retention. Keep the camera aimed strictly at the wardrobe. No credentials, private photos, database or trained weights belong in Git.

Set runtime environment variables via your shell or secret manager:

| Variable | Value / behavior |
|---|---|
| TEXTILE_MODE | `cloud` enables the Astra adapter; default offline |
| OPENAI_API_KEY | Supply privately at runtime (required only in cloud mode) |
| TEXTILE_AUTO_CONFIDENCE | Unset: cloud proposals require review; after calibration set a cutoff in (0,1] to allow validated high-confidence actions |
| TEXTILE_CAMERA_LAN | `1` binds all IPv4 interfaces for paired event uploads and keeps other routes local. Overrides TEXTILE_HOST when using `python -m textile`. |
| TEXTILE_HOST | Default `127.0.0.1`; use LAN binding only on a trusted private network |
| TEXTILE_PORT | Default 8000 |
| TEXTILE_DATA_DIR | Default `data`; independent local persistent directory |

PowerShell example (provide the key privately; never type it into a tracked file):
```powershell
$env:TEXTILE_MODE = "cloud"
python -m textile
```

The API uses GPT-6.3 Astra via structured Responses API output, then validates references, evidence, confidence, timestamps, and destination area before mutation. Actual model access, accuracy, latency and cost require testing with an authorized account. Confidence is not a calibrated probability. The model receives catalog records for both available and out garments; this baseline caps context at 40 garments and 20 pending questions. A request beyond the cap fails rather than silently excluding identities. Recommendation ranks prevalidated candidates; invalid or unavailable selections cannot be returned.

## Automatic ESP32-CAM tracking

Start with one full photo per garment. Aim one classic ESP32-CAM at a rail or folded shelf. Add a separate camera-visible storage area for each additional camera. Use **Scan → Automatic cameras** to pair devices. See [firmware setup and first test](firmware/README.md#classic-esp32-cam) and [the illustrated timing example](docs/CAMERA_CAPTURE_PLAN.md#example-with-a-shirt-on-the-rail).

Each board checks its own view every five seconds. Motion triggers faster local checks. After two stable seconds, a lasting change sends **one batch of two or three photos**. Idle checks and transient changes send nothing. **Review** shows the sequence offline. In cloud mode, enabling an area authorizes automatic analysis of its batches with wardrobe references. Missing garments alone cannot trigger an automatic removal. Only explicit outfit confirmation creates wear history.

For the hardware trial, use `TEXTILE_CAMERA_LAN=1` on an isolated trusted network. Run the UI on the server computer at [127.0.0.1:8000](http://127.0.0.1:8000). Camera tokens are held in memory and expire on server restart. HTTP is unencrypted. Keep personal photos and runtime data out of Git.

## ESP32 live camera

This separate manual viewer requires an explicit snapshot. It needs CameraWebServer firmware.

**Check the board first.** The following setup and the reference sketch target a XIAO ESP32-S3 Sense. For a classic ESP32-CAM on a USB serial carrier, see the [board notes](firmware/README.md#classic-esp32-cam) before choosing firmware.

1. Flash Seeed's official [CameraWebServer / Video Streaming example](https://wiki.seeedstudio.com/xiao_esp32s3_camera_usage/#project-ii-video-streaming), with the XIAO ESP32-S3 Sense camera pin map and PSRAM enabled. Configure Wi-Fi privately in your local (untracked) Arduino sketch, not this repository.
2. Once connected, read the camera's IPv4 address in Serial Monitor. Check its camera web page, then stop/close the other viewer before connecting Textile Factory.
3. Start this application normally on loopback (`python -m textile`). The Python host and device need to be on the same trusted LAN. The backend initiates the camera connection, so you do not need to expose FastAPI on the LAN or change the default bind address.
4. Open **Scan → Live wardrobe camera**. Enter only the camera's private IPv4 address (no scheme, port, path or credentials), choose a camera-visible storage area, and click **Connect & preview**.
5. Click **Capture & process** once to send a snapshot through inventory analysis. In offline mode it becomes a manual review; in cloud mode only that explicitly captured image is sent for analysis. Use **Open review** to inspect the result. Stop preview or disconnect when finished.

The integration proxies the standard camera JPEG endpoint (port 80, `/capture`) and MJPEG endpoint (port 81, `/stream`). It keeps the latest fresh live frame in memory, discards it when preview ends, and uses it for manual capture rather than opening a competing camera request. Only one camera/viewer is supported. IP settings are runtime-only; no camera images or IP addresses are committed or saved by preview. No continuous cloud inference or automatic motion-triggered analysis is enabled. Live hardware verification is still required.

**Safety:** keep the camera on a trusted private LAN and do not port-forward its HTTP service. The baseline has no authentication/TLS, so it is not suitable for an untrusted network. The backend permits literal RFC1918 IPv4 addresses and fixed camera paths/ports only, without web proxies or redirects. This limits but does not eliminate private-network request risk if the app is exposed. Stop other camera viewers; start with VGA or QVGA JPEG if buffering or Wi-Fi instability occurs.

The prior `firmware/wardrobe_camera/wardrobe_camera.ino` sketch is a separate reference for periodic **push** capture, not the live-stream firmware. See [firmware setup](firmware/README.md) for both options. Do not enable unattended cloud capture before evaluating a trigger and cost budget.

## Project layout

| Path | Purpose |
|---|---|
| textile/api.py | FastAPI routes, image ingestion, local static UI |
| textile/service.py | Domain rules, capture pipeline, matching reviews, temporal updates, outfit logic |
| textile/store.py | SQLite schema and transactions |
| textile/models.py | Astra adapter and constrained recommendation ranking |
| textile/demo.py | Synthetic reproducible workflow |
| static/ | Responsive browser UI, no third-party assets |
| firmware/ | Arduino camera reference integration |
| tests/ | Automated unit and integration checks |
| docs/ | Architecture, implementation backlog and verification |

This is a working, single-process prototype, not a production or multi-user service. Bind to loopback by default. No authentication or TLS yet; only expose to an isolated trusted LAN while testing; never expose publicly. For actual cloud processing a backend with internet access is required, so that mode is **not air-gapped**. The offline mode is usable without the internet after installing dependencies; stage dependencies separately if needed.
