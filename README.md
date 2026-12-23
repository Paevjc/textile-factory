# Textile Factory

A single-user wardrobe tracker and outfit customizer. It tracks hanging/folded garments, reviews uncertain visual matches, and separates inventory events from confirmed outfits and future plans.

# Demo
https://github.com/user-attachments/assets/54e80edc-6218-43db-a6bb-dbe3462d993a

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

Use the existing CameraWebServer firmware on the classic ESP32-CAM/OV2640. Keep the app host and camera on a trusted LAN. Enroll one front photo per garment and optionally add a hanging/side reference from its Wardrobe card, then aim the camera at one rail or folded shelf.

1. In **Scan**, enter the camera's private IPv4 address and choose **Connect & preview**. Choose a model and **Auto-update confidence**, then select **Start tracking**. Hold still for one second until **Baseline locked** appears. Use **Retake baseline** if you deliberately move the camera.
2. Take out a garment or put it back. After two steady seconds, the server sends **Before** and **Settled change**, plus **Movement** if available, one optional paired changed-region close-up, up to 20 eligible front references and at most three alternate views in one request. Continuous preview stays local.
3. Separate garment identity and change-evidence scores must both meet the threshold. A confident match marks one known garment unavailable when visibly taken out, or available when visibly back in storage. A gap, empty hanger or hidden fold alone cannot mark a garment out. Confirm or dismiss the latest uncertain match in **Scan**, or earlier ones in **Wardrobe → Pending changes**. Scan shows the model's visual reason and both scores. Inventory changes never record wear.
4. To compare models, stop tracking, select **gpt-6.2-sol** or **gpt-6.3-astra** and start again. Switching applies only to that tracking session. Opening another tab in the app stops tracking. An already submitted request may finish.

| Variable | Value / behavior |
|---|---|
| TEXTILE_MODE | `cloud` enables provider calls; default offline |
| OPENAI_API_KEY | Supply privately at runtime |
| TEXTILE_MODEL | Defaults to `gpt-6.2-sol`. An override such as `gpt-6.3-astra` sets the server default and initial Scan selection. |
| TEXTILE_TRACK_CONFIDENCE | Defaults to 0.85. Choose 80%, 85%, 90%, 95% or the configured value in Scan before starting. Both scores must reach the session cutoff. |
| TEXTILE_TRACK_MAX_EVENTS_PER_HOUR | Default 12 rolling-hour attempts, persisted locally |
| TEXTILE_CAMERA_LAN | Default 0; 1 exposes only paired event uploads to LAN |
| TEXTILE_HOST | Default 127.0.0.1; do not expose the app publicly |
| TEXTILE_PORT | Default 8000 |
| TEXTILE_DATA_DIR | Default `data`; use ignored `artifacts/` for separate test runs |

See [CONTEXT.md](docs/CONTEXT.md) for runtime setup, test instructions and limitations. Cloud tracking uses a fixed endpoint, `store:false`, reduced images and one bounded request per qualifying event. The app has no general sign-in or TLS. Never expose the camera or backend publicly. Keep credentials and local runtime data out of Git.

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
