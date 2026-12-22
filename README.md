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

Run tests: `python -m unittest discover -s tests -v`.

## Cloud vision (primary architecture)

The product specification prioritizes cloud-based GPT-6.3 Astra for vision and outfit ranking. The earlier offline design is retained only as a development mode and optional future deployment strategy. No cloud request is made by default. Cloud mode explicitly sends selected captures, prior frames, relevant garment reference crops and unresolved sighting context to the OpenAI Responses API. The application requests `store:false`; this is not a guarantee of zero provider retention. Keep the camera aimed strictly at the wardrobe. No credentials, private photos, database or trained weights belong in Git.

Set runtime environment variables via your shell or secret manager:

| Variable | Value / behavior |
|---|---|
| TEXTILE_MODE | `cloud` enables the Astra adapter; default offline |
| OPENAI_API_KEY | Supply privately at runtime (required only in cloud mode) |
| TEXTILE_AUTO_CONFIDENCE | Unset: cloud proposals require review; after calibration set a cutoff in (0,1] to allow validated high-confidence actions |
| TEXTILE_HOST | Default `127.0.0.1`; use LAN binding only on a trusted private network |
| TEXTILE_PORT | Default 8000 |
| TEXTILE_DATA_DIR | Default `data`; independent local persistent directory |

PowerShell example (provide the key privately; never type it into a tracked file):
```powershell
$env:TEXTILE_MODE = "cloud"
python -m textile
```

The API uses GPT-6.3 Astra via structured Responses API output, then validates references, evidence, confidence, timestamps, and destination area before mutation. Actual model access, accuracy, latency and cost require testing with an authorized account. Confidence is not a calibrated probability. The model receives catalog records for both available and out garments; this baseline caps context at 40 garments and 20 pending questions. A request beyond the cap fails rather than silently excluding identities. Recommendation ranks prevalidated candidates; invalid or unavailable selections cannot be returned.

## ESP32 camera

See [firmware setup](firmware/README.md). Start with phone photos before attaching the XIAO. The firmware is a reference integration, not yet compiled or tested on the physical board. Periodic capture is an intentionally simple baseline; it can incur cloud costs and miss brief events. Do not enable unattended cloud capture before evaluating a trigger and cost budget.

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
