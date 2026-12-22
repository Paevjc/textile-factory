# Baseline verification

Verified locally before repository push (Python 3.12):

- 18 automated tests passed: synthetic setup and rescan, duplicate prevention, rail removal and empty hanger, bulk return, hidden folded items, ambiguous counts and individual review, cross-area move, stale observations, delayed wear confirmation, independent favorites/calendar/history, retries, camera and phone HTTP ingestion, restart persistence, model confidence gate, malformed ranking fallback, unknown model ID rejection, and mock Astra structured response contract.
- Python byte-compilation, JavaScript syntax check, dependency consistency, and Git diff whitespace check passed.
- Real Uvicorn HTTP smoke test passed for health, app HTML/JS/CSS, OpenAPI, synthetic catalog, saved image serving and recommendations.
- Browser end-to-end interaction test could not run because Chromium's executable was absent; visual/interactive UI verification remains outstanding.
- Arduino CLI was unavailable; ESP32 sketch is an uncompiled integration reference. Physical XIAO connection and wardrobe views are untested.
- No actual cloud request or personal photos were used. The Astra transport is tested against a mocked response; live access, schema compatibility, confidence calibration, garment-level accuracy and cost remain outstanding.

Run the local application, use the synthetic demo, then test real photos with a privately configured authorized cloud account. Keep cloud automatic updates off until a held-out wardrobe trial establishes a threshold. Never commit runtime data or secrets.

## Live camera integration verification (v0.2)

- 28 automated Python tests passed (18 previous regression tests + 10 camera tests), including fragmented MJPEG parsing, frame size/header validation, private IP restrictions, no redirects, hidden areas, single-viewer cleanup, current-frame capture/retry, and explicit cloud-call gating.
- Node.js simulated DOM smoke test passed for startup, connect, preview, capture without interrupting preview, stop, restart, and navigation cleanup. Browser-level visual testing remains outstanding.
- Real Uvicorn HTTP smoke test with an injected simulated ESP32 transport passed: stream proxy, fresh frame status, snapshot while streaming, idempotent retry, stop and disconnect. The simulated camera received only the connection probe and one stream request.
- No physical camera, actual private wardrobe images, real IP configuration or live cloud account was used. Hardware verification is pending. Continuous motion-triggered capture remains disabled.

## Classic ESP32-CAM bench check

This check covers a classic ESP32-CAM on a CH340 serial carrier. It does not validate the XIAO reference firmware.

- The bootloader identified an original ESP32. Windows rejected a request to change the serial settings. The existing 115200 8N1 configuration worked.
- The installed firmware listed stored JPEGs but did not advertise a camera address or send a live JPEG during the serial observation. No stored photos were opened.
- A temporary RAM diagnostic used the AI Thinker camera pin assignments. The sensor returned the OV2640 identifiers `0x26` and `0x42`. The first DMA attempt returned no samples. Direct GPIO sampling at a slower sensor data clock returned two fresh JPEGs. Both decoded at 160 × 120 pixels in memory, one at 1,501 bytes and the other at 1,487 bytes. The test did not save or upload the frames. The board restarted into its original firmware.
- This verifies the camera sensor and a low-resolution capture path. Wi-Fi delivery, the live viewer, sustained timing, image quality for garment recognition and real Astra inference remain unverified.

### Image counts and area isolation

An additional local check used synthetic JPEGs, a temporary database and a mocked Astra transport. A setup photo created one reference garment. A rail event supplied three new images. The mock received five images because the adapter included a prior view and a catalog reference. The first shelf event supplied two images and the mock received three. The next rail request used the last rail image as its prior, even though the shelf was scanned more recently. Retrying a processed batch with the same ID, timestamp and bytes did not repeat inference.

Those results describe the original manual capture pipeline. Automatic events carry their own baseline and skip that extra prior image.

## Automatic camera integration (v0.3)

### Verified without flashing

- Arduino CLI 1.6.1 compiled `firmware/esp32cam_motion` with Arduino-ESP32 3.3.13 and `esp32:esp32:esp32cam`. The build used 1,032,698 bytes of program storage (32%) and 79,136 bytes of global RAM (24%). These numbers exclude runtime allocations. The local checkout path contained an apostrophe, so the CLI built a temporary copy. All three source hashes matched after compilation.
- Five host C++ detector tests passed with MSVC and warnings treated as errors. The tests cover noise, brightness, independent rail and shelf views, transient changes, the settling interval, frame selection, obstruction, retries, reset and timer rollover. Reproduce with the command in [AGENTS.md](../AGENTS.md#camera-testing-and-handover).
- Additional temporary host simulations exercised the sketch with synthetic camera buffers, a simulated clock and a local mock transport. They checked fresh-frame filtering, two- and three-part multipart bodies, private address validation, HTTP 503 followed by 200 with the same ID and images, HTTP 403 pause and serial reset. These checks do not measure physical capture latency or wireless reliability.
- 40 Python tests passed, including the original workflows, front-photo enrollment, an offline folded-item shortlist, learned examples, motion evidence checks, separate locations, session revocation, LAN restrictions and stale delivery. With a mocked Astra transport and no catalog, three scene frames produced exactly three image inputs despite an earlier phone scan. An acknowledged retry did not repeat analysis.
- Python byte-compilation, JavaScript syntax and the Node.js simulated frontend tests passed. Headless Microsoft Edge against real local Uvicorn exercised the combined app at 1200 and 375 pixels wide with synthetic garment drawings. It enrolled a front photo, added a visible shelf, paired the rail, uploaded and retried one event, displayed a passive review count, revoked the token, showed the three frames and saved a confirmed reference. The garment became unavailable and wear history stayed empty.

### Mixed wardrobe views

The storage inference update was tested with synthetic images and a mocked model. An event from an existing camera carried its own baseline and produced a hanging-item position hint. A simulated camera move on the default Wardrobe view routed a proposed removal to review, leaving the garment available and wear history empty. The Edge check enrolled clothes without storage setup, added two camera slots, paired the default camera, retried an upload and confirmed that removing a garment updated the planned outfit without recording wear. No physical device or live cloud inference was used for this check.

### Physical tests still open

No motion firmware was written to the bench board. Test VGA capture and PSRAM first, followed by thumbnail decoding, Wi-Fi upload, interruption and recovery, missed fast removals, lighting changes, folded stacks and simultaneous updates across areas. Use the [board setup](../firmware/README.md#classic-esp32-cam) and [test matrix](../AGENTS.md#camera-testing-and-handover). Record actual timings, missed actions and false changes alongside the build version. No live Astra call was made. Access, garment recognition accuracy, confidence calibration, response times and cost remain unverified.

The separate CameraWebServer live preview and one stationary browser control have since been verified on physical hardware. See the [current project status and blind test procedure](CONTEXT.md) for those results and the remaining side-view trials.

## Removal-test reference previews and cloud setup

- A local Chrome check used a mocked prediction response to verify that the ranked list uses garment names rather than internal IDs. Hover and keyboard focus show the front photo, click or tap keeps it open, and selecting an actual outcome shows the corresponding photo before scoring. This checks the interface, not detection accuracy.
- The OpenAI model lookup for `gpt-6.3-astra` succeeded with an authorized key, and the cloud instance reported `mode=cloud`, `model=gpt-6.3-astra`, and `auto_confidence=null`. No frames or garment references were sent to the provider during this check. The offline instance was verified separately.
- Next physical trial: capture one hanging garment before, during clear removal, and after; submit that sequence explicitly in cloud mode and reveal the answer only after the prediction. Add folded and similar-shirt trials and an empty-hanger control. Record first-choice and shortlist matches, false alerts, response time and failures without including any photos or credentials in Git.

## Three-tab live tracking (v0.4)

- 57 Python tests passed, including nine new synthetic/mocked live-tracker cases: stable and transient controls, distinct ordered sequence, missed-middle rejection, single-ID mutation, duplicate suppression, stale/ambiguous/reframed outputs, persisted hourly request cap, compact model payload, approved-reference import and manual status correction. The loop was exercised with a simulated fresh-preview source.
- New simulated frontend workflow passed: three tabs, reference import, explicit cloud consent, ordered triplet/result display, unavailable status, manual correction, preview cleanup. Python compile, JavaScript syntax, five host C++ motion tests and diff whitespace checks passed.
- No actual provider requests or physical camera tests were performed during this update. The earlier successful Astra/manual camera observations remain historical. Terra/Luna cost, accuracy and latency need a real authorized bench trial.

### Handheld baseline follow-up

- User reports the initial baseline cannot stabilize when holding the camera by hand. Added bounded translation matching (±4 px on 80 × 60 analysis thumbnails), separate 5% baseline/settling/start tolerance and 2.5% triplet evidence threshold, and on-screen raw vs corrected change metrics. Before view is preserved under brief broad movement; incomparable settled views still fail closed. The service checks the same registered evidence before paid inference.
- Synthetic regression: periodic source translations establish a baseline with no event; translated removal emits one valid triplet; reframe-only and pure translation sequences are rejected. Full 60 Python tests and frontend simulation pass. No new dependencies, images, camera records, or model calls. Real handheld camera testing is pending; rotations/zoom/perspective shifts remain unsupported and a fixed mount remains preferable.

## Baseline and settled change comparison

The isolated `d1efec1` snapshot passed 70 Python tests, Python compilation, JavaScript syntax, the simulated frontend workflow and five host motion detector tests. The existing reference import test reads the approved local crops. Detection tests use synthetic scenes and mocked provider responses.

- Synthetic camera sequences covered fast two-frame changes, a distinct optional movement view, a small persistent change below 5%, shake, lighting, brief browsing, obstruction, frame gaps and a second change during a slow request. Disarming dropped an unsent event.
- A local HTTP check with synthetic frames and mock model transport exercised a Sol session that deferred a removal, manual confirmation, and an Astra session that returned the item. Two requests were recorded. Wear history remained empty.
- Headless Edge with intercepted requests checked consent, switching models, image labels, a pending return and confirmation. Scan and Wardrobe fit 375 px mobile and 1120 px desktop viewports.
- The physical camera and live providers were not used for these checks. They establish workflow behavior only. Use the [physical test plan](CONTEXT.md#physical-verification-still-needed) to measure actual misses, incorrect changes, latency and confirmation frequency.

### Inventory confirmation and refresh

- The main integration checkout passed 73 Python tests, Python compilation, JavaScript syntax, the frontend simulation and five host motion tests. Model input tests checked that the allowed garment IDs exactly match the supplied catalog references.
- A synthetic two-shirt HTTP test reproduced an ambiguous change with no selected garment. The user selected one shirt, confirmed a removal and saw the updated result in Scan. A fresh database connection showed only that shirt out, no pending change and no wear record. A duplicate confirmation was rejected.
- Headless Edge with intercepted requests verified that a late response updates Outfit Builder without losing typed edits. The updated styling passed the desktop and mobile checks. These tests used simulated model decisions and do not measure garment recognition accuracy.

### Focused identity and alternate reference follow-up

- 77 Python tests passed (synthetic aligned change crops, local colour ranking without candidate exclusion, capped confirmed alternates, independent identity/change scores, ambiguous two-frame identity preserved, chronology, positive-evidence gating, one request per event and no wear changes). Python compile and JavaScript syntax passed.
- Frontend simulation passed: alternate-photo upload, both confidence scores, model visual explanation, and inline confirmation in Scan without disarming the feed, plus the earlier catalog/builder flows.
- No actual hardware, paid provider request, new real image, dependency or model weights were used. Recognition accuracy, confidence calibration and cost per real event remain pending. The extra crop and optional views are bounded to one extra close-up image and three alternate references per cloud request.

### Handheld baseline and generated photo check

- The integrated build passed 81 Python tests, Python compilation, JavaScript syntax and frontend checks, and five host motion tests. The mocked desktop and mobile browser checks covered the confidence selector, manual retake and inline confirmation with both scores visible.
- Submitted two generated 1448 × 1086 wardrobe photos to the offline removal test. The first showed five shirts and the second showed the same rail with the red tropical-print shirt gone. The local matcher returned only the red shirt from five synthetic colour references. Identical input returned no match. The live detector produced one two-frame event with 13.8% residual change. The focused reference ordering also placed the red shirt first.
- Repeated one JPEG with two small simulated offsets and then returned to the original position. The previous code issued three false events and replaced its baseline three times. The revised detector issued zero events and held its initial lock in this sequence. This test covers translation only.
- Replayed the pair through the tracking API with a mock provider response suggesting the red shirt for confirmation. No departure was visible. Inventory stayed unchanged until confirmation. A fresh database connection showed one garment out, four available and no wear record. No camera images were committed.
- The 85% initial cutoff is a tuning choice. Real camera shake, model scores and automatic identification accuracy still need physical trials with Sol and Astra.
