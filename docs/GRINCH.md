# Grinch mode

In **Scan**, expand **Grinch mode** to compare a hand seen during a clothing removal with examples you saved. A warning means the observed hand proportions differed from those examples. The camera cannot establish who took an item. Similar hands may match, and your own hand may look unfamiliar.

## Install the optional detector

Run from the project root. Skip setup if the Grinch environment and both models are already installed. Keep the normal app environment for development without OpenCV.

```powershell
uv venv --python 3.12 artifacts/grinch-local
uv pip install --python artifacts/grinch-local/Scripts/python.exe -r requirements-grinch.txt
.\artifacts\grinch-local\Scripts\python.exe -m textile.grinch.assets
```

The setup command downloads the [palm detector](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/palm_detection_mediapipe) and [hand pose model](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/handpose_estimation_mediapipe) from OpenCV Zoo. It checks both SHA-256 values and loads the networks on the CPU. Weights stay in the ignored `artifacts/grinch` folder. Runtime and tests never fetch weights. The existing camera firmware is unchanged.

## Calibrate locally

Keep the same data directory when switching between local and cloud runs. The profile is specific to that catalog path. Use a separate catalog when experimenting, and run only one server per catalog.

```powershell
$env:TEXTILE_MODE = "offline"
$env:TEXTILE_CAMERA_LAN = "0"
$env:TEXTILE_PORT = "8002"
.\artifacts\grinch-local\Scripts\python.exe -m textile
```

1. Open [the local app](http://127.0.0.1:8002), select **Scan**, and connect to your existing CameraWebServer on a trusted, isolated LAN. Use a fixed view of the reach area. Only include people who agree to testing.
2. Leave automatic tracking off. Expand **Grinch mode** and choose **Check my hand** while reaching in with one hand. Look at the box and points. Choose **Save as my hand** only for a clear example of your own hand. Each preview expires after one minute.
3. Save at least ten distinct examples per hand. Vary your grip, angle and lighting. Avoid covering fingertips or including another hand. If left and right appear reversed, check the camera's mirror setting before enrolling. Reset and recalibrate after changing that setting.
4. Once ready, **Check my hand** compares two fresh, distinct preview frames locally. Hold your reach for a moment. Try several new reaches without saving them. An unclear view, a single image or conflicting evidence gives an inconclusive result. There are no garment calls, alerts or inventory edits during calibration.

## Monitor removals

Stop the calibration server. Follow the [cloud configuration](CONTEXT.md#runtime-configuration-and-cost) with the same catalog and the Grinch Python executable. Keep credentials in the process environment. Select the tracking model in **Scan**, then choose **Arm Grinch mode** and review the consent prompt. Ordinary **Start tracking** keeps hand checks off.

- The existing tracker sends two or three settled event images and the eligible garment references to the selected cloud model. Those images may show hands. Continuous video, calibration images, extra hand views and profile measurements stay local. Grinch mode adds no model calls to the existing hourly budget.
- A local buffer samples the same stream up to eight times per second, capped at 12 MiB, 160 frames and 15 seconds. It freezes up to 12 distinct views for the event before the next change. The extra JPEGs are released after local comparison. Normal Scan still holds its latest garment event images in memory.
- A confirmed removal with a clear mismatch produces one warning for that event. A possible change waits for **Wardrobe → Pending changes**. A return, dismissal, browsing or disappearance alone cannot trigger a warning. A missing, mixed, blurred or inconclusive hand is listed as **Hand unclear**. Hand checks and feedback never change availability, location, wear or calendar data.
- **That was me** offers to add a clear sample while it is available. An unconfirmed measurement expires after ten minutes or a server restart. **Wasn't me** and **Dismiss** never teach the profile. Use Wardrobe separately to correct inventory.
- By default, leaving Scan stops tracking. **Keep monitoring after leaving Scan or closing this page** explicitly gives the server the single camera stream. The browser preview closes. Leave the computer awake and the server running. **Stop Grinch mode** is available across tabs. A request already sent can finish. A lost feed, provider failure, hourly limit or restart ends monitoring. Restarting never arms it automatically.

## Alerts and storage

The banner and recent removals appear locally. Chimes and desktop notifications are opt-in while the page is open. A closed page cannot show these alerts.

For optional phone alerts, subscribe privately to a random, access-controlled [ntfy.sh topic](https://docs.ntfy.sh/publish/). Configure `TEXTILE_GRINCH_NTFY_TOPIC` on the server with 24–64 letters, digits, hyphens or underscores. Set `TEXTILE_GRINCH_NTFY_TOKEN` if needed. Keep the topic and token secret. Enable **Send generic alerts via ntfy.sh** before arming. Anyone with access to a topic can see its messages.

The server sends a generic text warning through ntfy.sh only for an opted-in mismatch confirmed within that armed session. It sends no garment name, camera address, image, hand measurement or event ID. There is no automatic retry. In-app history remains available if delivery fails. A later manual confirmation after disarming updates local activity only.

The per-catalog profile lives in `%LOCALAPPDATA%\.textile-grinch` on Windows, or `~/.textile-grinch` when that variable is absent. The file contains up to 40 confirmed measurement sets per side and 50 recent checks with event times, decisions, feedback and confirmed garment labels. Treat this local file as sensitive. It uses the OS account's file permissions and is not encrypted by the app. Stop tracking and select **Reset profile** to delete it and clear pending hand checks. This leaves the wardrobe and its event history intact.

## Verification

Run the [offline checks](../AGENTS.md#offline-checks) with the Grinch environment, plus the panel checks below.

```powershell
.\artifacts\grinch-local\Scripts\python.exe -m unittest discover -s tests -p "test_grinch*.py" -v
node --check static/grinch.js
node tests/frontend_grinch.cjs
```

The native CPU smoke test uses a procedurally drawn hand, its rotation and negative controls. Other tests use synthetic frames, scripted measurements and mock transports. Optional native checks skip when dependencies or weights are missing. These checks cannot establish real identification accuracy.

Before relying on warnings, run separate trials of your own reaches and consenting participants' reaches on the mounted camera. Count matches, false alerts, missed mismatches, unclear hands and missed removals separately. Include quick grabs, folded items, hanging items, poor lighting, sleeves and hands obscured by clothing. Check network loss, an empty hanger, dismissal, a confirmed return and a stop during analysis. Record aggregate results only. The current similarity thresholds are experimental. No physical, paid cloud or real phone-delivery trial was performed during implementation.
