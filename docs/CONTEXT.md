# Textile Factory — status and handoff (2026-12-22)

## Product and current implementation

The three product tabs are **Outfit Builder**, **Wardrobe**, and **Scan**.
- Builder cycles/shuffles available garments, saves/loads looks, and optionally requests a recommendation; reasons are displayed in the builder.
- Wardrobe retains all enrolled garments. "Available" means in storage; internal `out` and `uncertain` display as "Unavailable". A confirmed live removal sets exactly one known garment to `out`. Manually mark it available when returned or correct a bad prediction. No automatic return or wear inference.
- Scan connects to the existing AI Thinker ESP32-CAM/OV2640 CameraWebServer feed. Start preview, then explicitly **Start removal tracking**. The server samples the same fresh MJPEG frames; no second camera connection, firmware replacement, manual capture buttons, scoring, or actual outcome selector.
- The former Review, Today, Planner, History, blind-test and paired-camera screens are removed. Their legacy APIs/database records are retained for migration/backward compatibility, not used by the three-tab UI.

The five approved cropped photographic references under [wardrobe-references/](wardrobe-references/) are the base shirts. On an empty Wardrobe, click **Load reference shirts** to register the five without using the cloud. Existing catalogs are left intact (import refuses nonempty catalogs to avoid duplicates). Synthetic shirts remain available as an offline option. No new private images or credentials are tracked.

## Live removal workflow

1. On the computer hosting the Python app, use the existing trusted LAN and local browser. CameraWebServer exposes `/capture` and `:81/stream`; the backend stays on loopback.
2. Connect and preview. Point the camera at the wardrobe; use a fixed mount when possible, or hold the same framing. Start removal tracking and accept the cloud/inventory consent. Wait for “Monitoring · baseline ready” (one second of stable registered comparisons).
3. Local grayscale comparisons sample fresh frames at up to 4 Hz. On 80 × 60 thumbnails, compensate for small translations (±4 pixels per axis) and global brightness. Baseline/settling/start use a 5% residual-change threshold, while distinct triplet evidence retains the 2.5% threshold and 55% upper bound. Wait for two seconds of stability. Preserve the Before frame during temporary broad movement, but reject incomparable framing, prolonged motion, obscuration or missing distinct middle views. Scan reports raw vs corrected change, baseline readiness, stable seconds and movement duration. Display one Before/During/After triplet.
4. One cloud request receives the three frames plus front photographs of available known garments (maximum 20; no pending reviews/history/alternate views). Images are resized to at most 640 px on the longest side. Structured output must identify a single known ID, comparable framing, observed positive removal and confidence >= the configured cutoff. Unknown/ambiguous/no-removal results leave inventory unchanged. No automatic escalation/retry.
5. Persist a request reservation and final decision, plus the garment transition in SQLite. The UUID/digest prevents duplicate inference; counters survive restart. Preview and latest triplet stay in RAM only, not on disk. The UI shows the result and updates Wardrobe; the previous state can be corrected manually there.
6. Stop tracking/preview or leave Scan to disarm. An inference already sent may finish and update inventory; the tracker re-baselines after analysis. It cannot capture another event while inference is busy.

## Runtime configuration and cost

Keep the current authorized API key in the server process environment; never commit or paste it. Use the same data directory as your existing catalog; test first with a separate ignored data directory if desired.

```powershell
$env:TEXTILE_MODE = "cloud"
$env:TEXTILE_MODEL = "gpt-6.1-terra"
$env:TEXTILE_TRACK_CONFIDENCE = "0.90"
$env:TEXTILE_TRACK_MAX_EVENTS_PER_HOUR = "12"
$env:TEXTILE_CAMERA_LAN = "0"
$env:TEXTILE_PORT = "8001"
python -m textile
```

Default model is GPT-6.1 Terra (visual matching, structured output); `TEXTILE_MODEL=gpt-6-luna` is an even cheaper candidate to evaluate, or `gpt-6.3-astra` for comparison. Model ID comes from runtime configuration and /health reports it. Per the [official pricing](https://developers.openai.com/api/docs/pricing), Terra standard short-context input/output rates are $1/$5 per million tokens vs $8/$40 for the repository's prior Astra model; Luna is $0.10/$0.50. These are rate comparisons, not measured cost/accuracy. Model account access is not verified here. Legacy auto-confidence is independent: leave `TEXTILE_AUTO_CONFIDENCE` unset. Live tracking applies its own opt-in confidence gate. Confidence is not calibrated probability.

The tracker caps cloud attempts per rolling hour per local data directory, including failed attempts; at the cap it disarms. It also stops on provider failure or an oversized catalog, rather than retrying or silently omitting available identities. This is a call-count guard, not a dollar budget. Configure provider spending alerts separately. Cloud inference uses `store:false`; this is not a zero-retention guarantee. No continuous cloud video. No public HTTP exposure.

## Verification and remaining work

- Prior physical setup: CameraWebServer on classic ESP32-CAM, OV2640, AI Thinker pinout; direct VGA JPEG and fresh MJPEG proxy verified. User reports acceptable Astra removal predictions but excessive cost. The existing separate ESP32 motion firmware was built previously; it is not required for live tracking.
- New verification: 60 Python tests (57 previous + 3 translation/jitter tests), simulated three-tab frontend workflow, Python compilation, JavaScript syntax, five host C++ motion tests. New tests use synthetic images/mocked provider and local approved reference import. Verify actual Terra/Luna response compatibility, cost, latency and side-view accuracy on the operator's separate computer.
- Test hanging/folded removal, similar shirts, rapid removals, browsing, empty hangers, changed lighting/framing, camera disconnect and provider outage. Record aggregate results. Modest translation is compensated locally, not rotation, zoom, major panning or perspective change. Handheld movement alone should not trigger the tested synthetic cases; a fixed mount remains recommended for reliable real removals. Missing movement frames, very small changes below the 5% start threshold and activity during inference may be missed; thresholds and confidence need physical calibration. Model evidence may still be wrong; Wardrobe has manual availability correction. No fallback to a larger model is automatic. Use a stable camera and lower-priced tier first.
- Roadmap: durable edge queue for events during inference, embeddings/shortlisting for catalogs above 20, device health, actual token/latency telemetry and model-cost/accuracy benchmark. Retain no personal images beyond the five previously approved tracked crops; protect all local runtime data and secrets.
