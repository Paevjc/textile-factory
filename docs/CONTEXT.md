# Textile Factory — status and handoff (2026-12-22)

## Product and current implementation

- **Outfit Builder** mixes available clothes, saves looks and offers optional recommendations.
- **Wardrobe** shows availability, manual corrections and pending camera changes. Start with one front photo per garment. For recognition on the rail, use **Add hanging / side reference** on an existing garment to save a close-up of that exact garment without creating a duplicate. An empty catalog can also import the five approved reference shirts. Offline mode offers synthetic shirts.
- **Scan** connects to one existing AI Thinker ESP32-CAM/OV2640 CameraWebServer feed. Use a steady view of a rail or folded shelf. No firmware change is required. The separate paired-camera firmware has different timing and endpoints.
- Older review, planner, history, trial and paired-camera screens are hidden. Their APIs and stored records are retained. Tracking never records wear or edits calendar plans.

## Live comparison workflow

1. On a trusted LAN, open the app on the host computer. In **Scan**, enter the camera's private IPv4 address. Choose **Connect & preview**. The server reads the existing MJPEG stream on port 81.
2. Select **Tracking model** and **Auto-update confidence**. Choose **Start tracking** and confirm the model and cutoff. Hold still for one second until **Baseline locked** appears. The camera framing stays locked for that session. Use **Retake baseline** to deliberately change the view. Retaking runs locally and does not change inventory or clear pending reviews.
3. The server checks fresh frames locally up to four times a second. It smooths 80 × 60 grayscale thumbnails before comparing them to reduce false changes at fabric edges. Original photos remain intact. The comparison compensates for small shifts of up to four thumbnail pixels per axis and global brightness changes. The initial baseline tolerates 5% residual change. A deviation of at least 2.5% starts observation. The changed view must settle for two seconds. A sample gap over one second restarts timing. After an obstruction or major shift, return to the previous view or retake the baseline.
4. One request contains **Before**, optional **Movement**, **Settled change** and one optional paired close-up of the aligned changed region. The full scenes remain authoritative. Local colour signatures order eligible catalog references by comparing available garments to the earlier crop and unavailable garments to the later crop. The server includes all eligible front photos and up to three confirmed alternate views. Images are reduced to 640 px longest side. Continuous preview stays local. The latest event photos stay in memory only.
5. The model reports separate garment identity and change-evidence scores, a known ID or null, the direction/evidence and a short visual reason. The server checks both scores, positive evidence, the original catalog and the current database. A plausible identity without clear direction is retained as a review, even if the model labels the action unchanged inconsistently. A valid automatic result changes at most one garment. Older events cannot overwrite later manual corrections. Reservations, final decisions, pending choices and inventory events survive restart in SQLite. A repeated event ID cannot spend twice.
6. The framing baseline stays fixed. The last distinct settled view serves as **Before** for the next comparison so the same removal does not trigger repeatedly and a return is detectable. The server can hold one more settled change during inference. Further rapid actions can be missed. Stopping tracking or leaving Scan discards unsent work. An already submitted request may finish.

| Visual evidence | Inventory outcome |
|---|---|
| Known available garment visibly leaving in Movement or clearly carried out in the final view | Mark unavailable when both scores reach the threshold |
| Known unavailable garment newly visible hanging or folded in storage | Mark available at the observed location when both scores reach the threshold |
| Plausible change with uncertain identity, direction or insufficient evidence | Leave inventory unchanged and show a pending choice in Wardrobe |
| Unchanged view, incompatible framing, invented ID or stale update | Leave inventory unchanged |

A gap, empty hanger or obscured stack alone cannot establish removal. For the latest pending change, select or confirm the garment directly in **Scan** without stopping monitoring; for earlier events, open **Wardrobe**. Inspect the selected garment's reference photo and choose **Confirm removal**, **Confirm return** or **Dismiss**. After a manual correction, stale choices expire. A mistaken automatic change can be corrected with **Mark available** or **Mark unavailable**.

### A change appeared in Scan but inventory stayed the same

- The server uses 85% by default. A previous `TEXTILE_TRACK_CONFIDENCE` setting remains the initial choice. Stop tracking to select 80%, 85%, 90%, 95% or the configured value. Both identity and direction must meet it. Lowering this cutoff can increase incorrect automatic changes. It does not change how the camera detects motion or waive the evidence requirement.
- If Scan still says “No uniquely supported removal”, update from `main`, restart the Python app and reload the page. That message came from the previous removal-only tracker.
- The current result explains which check stopped the update. Look for **Garment match**, **Change evidence**, and **Vision** (the model's visual explanation), plus the suggested reference photo when available. If the model cannot choose one garment, select the correct photo and confirm in Scan or Wardrobe. A score below the configured threshold or missing positive evidence needs confirmation even when the suggested identity is correct.
- For better identity matching, add a close-up showing each shirt from the camera's ordinary hanging angle. Avoid other garments, faces, background clutter and personal details in the reference. The latest confirmed view of up to three locally ranked garments may be sent per event.
- For the first trial, use one distinctive shirt. Keep it visible as you lift it off the rail, then leave the camera still for two seconds. Confirm the change in **Wardrobe** and check that **Outfit Builder** excludes it. Repeat with a return. Use the same setup for both models.

## Runtime configuration and cost

Use a private server environment for `OPENAI_API_KEY`. Use the same data directory as your existing catalog, or an isolated test directory. This example assumes the Python environment has been activated.

```powershell
$env:TEXTILE_MODE = "cloud"
$env:TEXTILE_MODEL = "gpt-6.2-sol"
$env:TEXTILE_TRACK_CONFIDENCE = "0.85"
$env:TEXTILE_TRACK_MAX_EVENTS_PER_HOUR = "12"
$env:TEXTILE_CAMERA_LAN = "0"
$env:TEXTILE_PORT = "8001"
python -m textile
```

Open [the local app](http://127.0.0.1:8001). The default is [GPT-6.2 Sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol). To compare [GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra), stop tracking, choose `gpt-6.3-astra` and start again. The server default from `TEXTILE_MODEL` is also available if configured differently. The selection applies only to live tracking. There is no automatic escalation or retry. Model access and actual costs depend on the account and request. Both confidence values are uncalibrated model scores. The same 0.90 threshold applies independently to both; the legacy single result score is their minimum (zero when no ID is selected). Legacy `TEXTILE_AUTO_CONFIDENCE` is independent.

Tracking stops on provider failure, more than 20 eligible references or when another request would exceed the rolling hourly limit. The budget includes failed attempts across models in the same data directory. It limits calls, not dollars. The extra close-up and optional alternate views may increase image tokens per call; no automatic retry/escalation is added. Compare accuracy and cost on the physical setup before changing thresholds or switching models. Requests set `store:false`. This does not guarantee zero retention. Keep the app on loopback and the camera on a trusted LAN.

## Recognition follow-up and limits

- The changed-region close-up and weak colour ordering address the prior full-scene/front-photo mismatch. They are not object segmentation, DINOv2/CLIP embeddings or verified physical recognition. A learned local model and cost/accuracy-based routing remain an optional next phase; no weights were downloaded and no new runtime packages are required.
- A two-frame event without direct removal evidence still requires confirmation. The optional Movement view is chosen using pixel differences and may show a hand rather than a garment. A camera view cannot prove which hidden or indistinguishable garment moved. A fixed mount and explicit alternate views help. No automatic availability change was relaxed.
- Tests use synthetic before/during/after images and mock structured results. The new recognition and prompt have not been evaluated against an actual feed or paid model. See [verification](VERIFICATION.md).

## Physical verification still needed

- With permission, test the same rail and folded-shelf actions separately on Sol and Astra. Use identical starting inventory and lighting. Restore availability between trials. Include a fast pickup, a visible return, two similar garments, a hidden fold, browsing without taking anything, an empty hanger, a brief obstruction and an interrupted feed.
- Record correct changes, incorrect automatic changes, misses, confirmation counts and response time by model. Keep credentials, addresses, personal photos and runtime databases out of Git.
- A fixed mount helps. The local check cannot compensate for zoom, rotation or large perspective changes. Small or low-contrast changes may not reach the threshold. A completely hidden garment cannot be identified from a camera view alone. See [verification](VERIFICATION.md) for the limits of the offline evidence.
