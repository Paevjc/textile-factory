# Textile Factory

A single-user wardrobe tracker and outfit customizer. It tracks hanging/folded garments, reviews uncertain visual matches, and separates inventory events from confirmed outfits and future plans.

## Quick start

Python 3.12; install pinned dependencies in a virtual environment.

```bash
python -m venv .venv
# Activate the environment for your platform.
python -m pip install -r requirements.txt
python -m textile
```

Open http://127.0.0.1:8000. In **Wardrobe**, load the five approved reference shirts on an empty catalog, or load the synthetic shirts in offline mode. Add clothes with one front photo and choose a category. **Outfit Builder** mixes available garments, saves/loads looks and optionally ranks available outfits. **Scan** is the live camera feed. The old trial scoring, review, planner and history screens are no longer exposed.

## Cloud vision (primary architecture)

Use the existing CameraWebServer firmware on the classic ESP32-CAM/OV2640. With the app host and camera on a trusted LAN, enter the camera's private IPv4 under Scan, connect and preview. Start removal tracking and confirm consent. The server waits for a distinct movement view and a settled scene (2 s), then submits Before/During/After and only available reference shirts; a supported confident single-ID removal makes that garment unavailable. Indeterminate evidence leaves inventory unchanged. Return or correct an item using the Wardrobe button. Stopping tracking does not cancel an already submitted inference.

| Variable | Value / behavior |
|---|---|
| TEXTILE_MODE | `cloud` enables provider calls; default offline |
| OPENAI_API_KEY | Supply privately at runtime |
| TEXTILE_MODEL | Default `gpt-6.1-terra`; override with e.g. `gpt-6-luna` |
| TEXTILE_TRACK_CONFIDENCE | Default 0.90; applies only to explicitly armed live tracking |
| TEXTILE_TRACK_MAX_EVENTS_PER_HOUR | Default 12 rolling-hour attempts, persisted locally |
| TEXTILE_CAMERA_LAN | Default 0; 1 exposes only paired event uploads to LAN |
| TEXTILE_HOST | Default 127.0.0.1; do not expose the app publicly |
| TEXTILE_PORT | Default 8000 |
| TEXTILE_DATA_DIR | Default `data`; use ignored `artifacts/` for separate test runs |

See [CONTEXT.md](docs/CONTEXT.md) for full runtime setup, cost comparison, test status and limitations. Cloud tracking uses a fixed endpoint, `store:false`, reduced images and one bounded request per qualifying event. A cheaper model is not guaranteed to match Astra accuracy. The app has no general sign-in or TLS; never expose the camera or backend publicly. Do not commit credentials or local runtime data.

The earlier explicit snapshot, manual review, outfit planning and paired ESP32 push APIs remain for backwards compatibility. The separate automatic motion firmware is documented in [firmware/README.md](firmware/README.md); the live feed workflow does not require flashing it. See [historical architecture](docs/ARCHITECTURE.md) and [verification](docs/VERIFICATION.md).

Tests: `python -m unittest discover -s tests -v` and `node tests/frontend_camera.cjs`. No live camera or account is required.

## Project layout

| Path | Purpose |
|---|---|
| textile/api.py | FastAPI routes, image ingestion, local static UI |
| textile/motion.py | Area pairing, automatic events, delivery status and notification counts |
| textile/tracking.py | Server-side motion trigger for existing MJPEG feed |
| textile/service.py | Domain rules, capture pipeline, matching reviews, temporal updates, outfit logic |
| textile/store.py | SQLite schema and transactions |
| textile/models.py | Configurable vision adapter and constrained recommendation ranking |
| textile/demo.py | Synthetic reproducible workflow |
| static/ | Responsive browser UI, no third-party assets |
| firmware/ | Arduino camera reference integration |
| tests/ | Automated unit and integration checks |
| docs/ | Architecture, implementation backlog and verification |

This single-process prototype binds to loopback by default. Pairing protects automatic uploads. The rest of the app has no sign-in or TLS. Only use camera LAN mode on an isolated trusted network and never expose the service publicly. Cloud processing requires internet access from the backend. Offline mode works without internet after installing dependencies.
