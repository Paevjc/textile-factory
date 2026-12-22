# System architecture

The current app supports one live camera viewer, phone setup and shelf scans, a shared catalog, cloud visual reasoning and human review. Local demo mode uses the same policy and persistence without calling any external service. No separate object detector or vector DB is needed for the initial trial.

The [camera capture plan](CAMERA_CAPTURE_PLAN.md) describes the proposed extension to one fixed camera per visible area. Each camera would check its own view every five seconds and send a short sequence only after a lasting change. The diagram below shows the current integration.

```mermaid
flowchart TD
  subgraph Edge
    CAM[XIAO ESP32-S3 Sense - JPEG capture]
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

**Live camera (v0.2):** the XIAO runs the standard CameraWebServer; FastAPI pulls JPEG snapshots and proxies MJPEG locally. A bounded incremental parser validates multipart headers, frame sizes and JPEG markers, exposing one active viewer. The latest fresh frame is retained only in RAM and used for an explicit snapshot. Capture retries retain the same UUID/frame in RAM until processing succeeds or a new connection is made. Preview never initiates cloud inference or stores frames on disk; the established capture policy is unchanged. The user chooses the camera-visible area. IP configuration is runtime-only, restricted to literal private IPv4 with fixed ports/paths, no redirects/proxies. No motion trigger yet.

**Perception:** 1–4 chronological frames + previous processed frame from same area + catalog and unresolved references. Astra returns structured proposals: add, present, remove, review, count. It has no SQL access. A validated proposal can mutate inventory only if it passes the action-specific evidence predicate and calibrated threshold; otherwise review. An explicit removal must have observed physical movement, not a missing detection. Count-only evidence records a group, not a fabricated identity. New entries require distinct positive evidence; exact reference crop repetition is independently guarded. Model text is untrusted; validate IDs, bounds and JSON, and reject entire invalid batches. User confirmation changes state at the source event time. No image evidence creates wear history.

**Outfits:** generate top + bottom + optional jacket using available items, then rank IDs with Astra. Deterministic neutral-colour fallback. Builder, save and plan operations never change availability. Plans snapshot the combination independently of saved favorites. The UI renders live availability; date does not guarantee future availability. Confirm only actual worn IDs; allow multiple entries per day and repeated garments across outfits. Removed-but-not-worn garments remain out.

**Security & scale:** localhost by default; private trusted network when integrating the camera/phone. Explicit cloud opt-in; only backend calls a fixed API endpoint. Strip EXIF metadata by re-encoding images, cap input, avoid credentials in logs/repo. No public deployment, role isolation, CSRF protection, encryption at rest or retention automation yet. Use a single worker and lock for serial capture processing. A future durable bounded queue/worker replaces synchronous inference under load. Keep offline build artifacts separate; no shared project services.

**Official integration references:** [Astra model](https://developers.openai.com/api/docs/models/gpt-6.3-astra), [vision input](https://developers.openai.com/api/docs/guides/images-vision), [structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs), [XIAO camera](https://wiki.seeedstudio.com/xiao_esp32s3_camera_usage/).

## API

Browse Swagger at /docs. Main routes:
- GET /health, GET /api/state
- POST /api/areas
- POST /api/captures (multipart: capture_id, area_id, source, captured_at, files; 1–4 images)
- POST /api/camera/{area_id} (raw JPEG, X-Capture-Id UUID header; server receive time)
- POST /api/live-camera/connect (private IPv4, camera-visible area); GET /api/live-camera/status, /api/live-camera/stream
- POST /api/live-camera/snapshot (capture UUID, explicit processing), /stop, /disconnect (under /api/live-camera)
- POST /api/reviews/{id} (resolve: add/present/remove/dismiss)
- POST /api/garments/{id}/put-away
- POST /api/recommend, /api/favorites, /api/plans, /api/wear
- POST /api/demo/{step} (offline only)

## Roadmap and verification boundaries

| Task | Baseline | Next step / acceptance |
|---|---|---|
| Setup + phone + rail camera ingestion | Working HTTP endpoints; MJPEG preview, manual snapshot; scripted demo; periodic-push firmware source | Flash physical XIAO; test connection, periodic capture, reconnect and actual frame quality |
| Cloud vision | Adapter + strict schema, fake HTTP response verified | Authorized cloud trial of two visually similar shirts, a unique jacket and folded item; measure exact identity and count |
| Confidence policy | Evidence gates, review-by-default cloud, configurable threshold | Set action-specific operating thresholds on held-out events; quantify false additions, wrong removals/returns and review burden |
| Catalog | Persistent IDs, reference crops, areas, transitions, review | Improve re-identification, grouped review resolution across changing viewpoints, multiple reference photos, duplicate prevention beyond exact crops |
| Rail scenarios | Synthetic scripted removal/return/empty hanger and stale events | Physical before/during/after testing of all hanger and laundry routines, moves between shelves and rails, empty hangers, browse without change |
| Outfit tools | UI, favorite/date snapshot, wear history, local fallback and Astra rank interface | Validate real outfit compatibility, daily suggestion grouping, add richer styling constraints |
| Privacy/operations | Local persistence, EXIF stripping, ignored runtime data, model opt-in | Choose retention and purge policy, add backup/restore, device auth, authenticated HTTPS before sharing network, separate durable job queue |
| Edge AI fallback | Offline manual/demo only | Evaluate wardrobe-specific lightweight model, INT8 TinyML or local vision model; compare mAP, identity error, latency, power; no unverified model weights committed |

Model confidence alone is insufficient. Recommended evaluation: false add, false merge/split, count MAE, missed event/false transition, review rate, p50/p95 capture-to-update latency, cost per selection, constraint-valid outfit rate. Confirmed history and plans must remain untouched by automated capture processing. The baseline establishes the vertical slice; it does not claim real-world wardrobe detection accuracy.
