# System architecture

## Current product (v0.4)

The [current handoff](CONTEXT.md) supersedes the earlier multi-screen prototype below. Scan explicitly arms a local CameraWebServer sampler. It compares a stable baseline with a settled change and includes a distinct movement frame when available. Local aligned change-region crops and coarse colour signatures provide focus and weak reference ordering, not identification or a decision. One Sol or Astra request compares full scenes, optional paired close-ups and all eligible front references plus up to three explicitly confirmed alternate views. The structured output separates identity and change confidence. The service checks positive evidence, both scores, direction and timing before changing availability in SQLite. Scan and Wardrobe display the visual reason and uncertain matches for confirmation. Camera events never record wear. The earlier architecture remains below for retained legacy APIs and firmware.

## Legacy architecture (v0.3)

The current app supports one live camera viewer, phone setup and shelf scans, a shared catalog, cloud visual reasoning and human review. Local demo mode uses the same policy and persistence without calling any external service. No separate object detector or vector DB is needed for the initial trial.

The [capture plan](CAMERA_CAPTURE_PLAN.md) explains how to add one fixed ESP32-CAM per visible area. Each camera checks its own view every five seconds and sends a short sequence only after a lasting change.

```mermaid
flowchart TD
  subgraph Edge
    CAM[XIAO ESP32-S3 Sense - JPEG capture]
    RAIL[ESP32-CAM - rail]
    SHELF[ESP32-CAM - folded shelf]
    PHONE[Phone - setup or shelf / drawer scans]
  end
  subgraph Single_host[Single trusted host]
    UI[Browser UI]
    API[FastAPI ingestion and domain API]
    IMG[(Local JPEG and reference crops)]
    DB[(SQLite catalog and event ledger)]
    CTX[Before/current frames + reference catalog + pending sightings]
    POLICY[Evidence and confidence gates / timestamp checks]
    REC[Available outfit candidate generator]
    REVIEW[Pending confirmations]
    HIST[Confirmed wear history]
    PLAN[Favorite and date-specific plans]
    CAM --> API
    RAIL -->|paired event| API
    SHELF -->|paired event| API
    PHONE --> API
    UI <--> API
    API --> IMG
    API --> CTX
    DB --> CTX
    CTX --> VISION
    VISION --> POLICY
    POLICY --> DB
    POLICY --> REVIEW
    REVIEW --> UI
    UI --> HIST
    UI --> PLAN
    DB --> REC
    REC --> RANK
    RANK --> UI
  end
  subgraph Cloud[Cloud - explicitly enabled]
    VISION[GPT-6.3 Astra structured proposals]
    RANK[GPT-6.3 Astra candidate ranking]
  end
```

**Storage:** areas (rail/shelf/drawer/other, camera-visible flag), garments (persistent UUID, reference crop, category/colour/pattern, separate availability/location, last-seen time and update watermark), captures (UUID, digest, first receipt or capture timestamp, frame refs, status), events (transition ledger), reviews (pending proposal and referenced crop), suggestions, favorites, plans and confirmed history.

**Manual preview** uses the standard CameraWebServer. FastAPI pulls JPEG snapshots and proxies MJPEG locally for one viewer. The latest frame stays in RAM. Only an explicit snapshot enters the capture pipeline. IP configuration is runtime-only, restricted to literal private IPv4 with fixed ports and paths. The viewer does not follow redirects or use proxies.

**Automatic cameras** each hold an independent baseline in RAM. One area token authorizes one event path. A server restart clears all tokens. In camera LAN mode only that event endpoint is reachable off the server computer. Disabling an area blocks future requests and batches still waiting on the processing lock. An analysis already in progress can finish. Devices send HTTP over a trusted LAN. No personal test images or credentials belong in the repository.

**Event ordering** uses the first receipt time minus elapsed milliseconds since the final JPEG. A retry reuses the recorded timestamp and checks the area, source and normalized image digest for that UUID. A completed delivery returns its previous result without repeating analysis. A failed analysis can run again. This approximates capture time without synchronizing device clocks. Network delay can still matter for near-simultaneous events.

**Automatic evidence** includes the device's baseline, optional movement and settled view in that order. Never prepend a previous phone or setup snapshot. A fixed camera can report only its own area. A second camera can identify that same garment in its new location. A removal requires a distinct middle frame and positive evidence. The final frame is required for additions, returns and counts. Timestamp checks prevent an older sighting reversing a newer update.

**Perception** uses one to four ordered images for manual scans. The default wardrobe separates phone and camera history. Automatic events supply their own baseline. Camera IDs identify independent views and do not prescribe the layout. In cloud mode, Astra receives catalog references, up to two confirmed alternate views per item and pending sightings. It estimates storage per item and checks for comparable framing. Reframing sends removal and count proposals to review. The backend validates IDs, bounds, evidence and confidence before applying changes. Only explicit confirmation creates wear history. Offline matching for automatic events compares colour histograms across the wardrobe and always requires review.

**Outfits:** generate top + bottom + optional jacket using available items, then rank IDs with Astra. Deterministic neutral-colour fallback. Builder, save and plan operations never change availability. Plans snapshot the combination independently of saved favorites. The UI renders live availability; date does not guarantee future availability. Confirm only actual worn IDs; allow multiple entries per day and repeated garments across outfits. Removed-but-not-worn garments remain out.

**Security & scale:** localhost by default; private trusted network when integrating the camera/phone. Explicit cloud opt-in; only backend calls a fixed API endpoint. Strip EXIF metadata by re-encoding images, cap input, avoid credentials in logs/repo. No public deployment, role isolation, CSRF protection, encryption at rest or retention automation yet. Use a single worker and lock for serial capture processing. A future durable bounded queue/worker replaces synchronous inference under load. Keep offline build artifacts separate; no shared project services.

**Official integration references:** [Astra model](https://developers.openai.com/api/docs/models/gpt-6.3-astra), [vision input](https://developers.openai.com/api/docs/guides/images-vision), [structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs), [XIAO camera](https://wiki.seeedstudio.com/xiao_esp32s3_camera_usage/).

## API

Browse Swagger at /docs. Main routes:
- GET /health, GET /api/state
- POST /api/areas
- POST /api/captures (multipart: capture_id, area_id, source, captured_at, files; 1–4 images)
- POST /api/camera/{area_id} (raw JPEG, X-Capture-Id UUID header; server receive time)
- GET /api/motion for camera-visible areas and delivery status. GET /api/motion/notifications for passive review and outfit counts.
- POST /api/motion/{area_id}/enable or /disable from the local UI. Enabling returns a token and path once.
- POST /api/camera/{area_id}/events with X-Camera-Token, X-Capture-Id (UUID) and X-Event-Age-Ms (0–86400000). Include Content-Length and two or three ordered multipart `files` parts of type `image/jpeg`. The board limits each JPEG to 160 KiB. The API allows 512 KiB each.
- POST /api/live-camera/connect (private IPv4, camera-visible area); GET /api/live-camera/status, /api/live-camera/stream
- POST /api/live-camera/snapshot (capture UUID, explicit processing), /stop, /disconnect (under /api/live-camera)
- POST /api/reviews/{id} (resolve: add/present/remove/dismiss)
- POST /api/garments/{id}/tracking-reference (local-only multipart photo of a known garment; no change to availability)
- POST /api/garments/{id}/put-away
- POST /api/recommend, /api/favorites, /api/plans, /api/wear
- POST /api/demo/{step} (offline only)

## Roadmap and verification boundaries

| Task | Baseline | Next step / acceptance |
|---|---|---|
| Setup + phone + camera ingestion | Manual snapshot, MJPEG viewer and automatic ESP32-CAM events per area | Verify board delivery, reconnection, real frame quality and detection thresholds on a rail and folded shelf |
| Cloud vision | Adapter + strict schema, fake HTTP response verified | Authorized cloud trial of two visually similar shirts, a unique jacket and folded item; measure exact identity and count |
| Confidence policy | Evidence gates, review-by-default cloud, configurable threshold | Set action-specific operating thresholds on held-out events; quantify false additions, wrong removals/returns and review burden |
| Catalog | Persistent IDs, reference crops, areas, transitions, review | Improve re-identification, grouped review resolution across changing viewpoints, multiple reference photos, duplicate prevention beyond exact crops |
| Rail scenarios | Synthetic scripted removal/return/empty hanger and stale events | Physical before/during/after testing of all hanger and laundry routines, moves between shelves and rails, empty hangers, browse without change |
| Outfit tools | UI, favorite/date snapshot, wear history, local fallback and Astra rank interface | Validate real outfit compatibility, daily suggestion grouping, add richer styling constraints |
| Privacy/operations | Local persistence, EXIF stripping, ignored runtime data, model opt-in | Choose retention and purge policy, add backup/restore, device auth, authenticated HTTPS before sharing network, separate durable job queue |
| Edge AI fallback | Offline manual/demo only | Evaluate wardrobe-specific lightweight model, INT8 TinyML or local vision model; compare mAP, identity error, latency, power; no unverified model weights committed |

Model confidence alone is insufficient. Recommended evaluation: false add, false merge/split, count MAE, missed event/false transition, review rate, p50/p95 capture-to-update latency, cost per selection, constraint-valid outfit rate. Confirmed history and plans must remain untouched by automated capture processing. The baseline establishes the vertical slice; it does not claim real-world wardrobe detection accuracy.
