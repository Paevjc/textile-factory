# Textile Factory: project status and test handoff

## Current state

The local app opens to the Concept C outfit builder. A garment can be enrolled from one front-facing photo with no storage setup. The site keeps a photographic reference for matching and a separate illustrated cutout for display. Confirmed alternate views can improve matching in the normal review workflow. **Wardrobe → Delete** hides an item from matching and new outfits while retaining historical records.

There are two independent camera workflows:

- **Scan → Live wardrobe camera → Removal test** uses the AI Thinker CameraWebServer feed. It is a manual blind trial, with no inventory or learning updates.
- **Scan → Automatic cameras** pairs boards running the separate motion firmware. Paired boards submit ordered frames for normal inventory review. This is a different firmware and a different test path; a successful CameraWebServer trial does not verify automatic uploads.

### Analysis modes

- [Offline removal test](http://127.0.0.1:8000/#removal-test): compares the before and after frames and ranks up to three candidates by colour in the changed region of the earlier image. The optional during frame does not affect this baseline.
- [Cloud removal test](http://127.0.0.1:8001/#removal-test): the local bench instance is configured for `gpt-6.3-astra`. To reproduce it, use the [cloud runtime setup](../README.md#cloud-vision-primary-architecture) with `TEXTILE_PORT=8001` and `TEXTILE_CAMERA_LAN=0`. Automatic inventory decisions remain disabled. The manual test sends the chosen frames in order, plus active garment references, only when **Predict removed garment** is clicked. The live preview stays local. Test results do not update inventory or add training examples.

Keep the two modes separate when recording results. The offline shortlist is a baseline, especially weak when items have similar colours or the camera moves. An empty hanger or disappearance alone does not establish removal.

## Run the blind trial

For a shareable demo, the [five fictional front images](../static/fixtures/shirts/) are in Git. Start the offline app with a separate, empty `TEXTILE_DATA_DIR` and select **Scan → Synthetic demonstration → Load test shirts** to enroll them. The white pair tests whether a model can distinguish a sleeve print from a plain shirt. You can also download the PNGs and enroll each with **Add clothes**. The images are illustrations, not physical side-view evidence.

The [five approved photographic crops](wardrobe-references/) are also available for manual enrollment with **Add clothes**. They are cropped front views with camera metadata removed. The synthetic loader does not enroll these photographs.

1. Follow the [local setup](../AGENTS.md#local-testing). Enroll each garment using only its front photo. Use a steady side view of the rack, or a view of a folded stack. Start live preview and open the [Removal test](http://127.0.0.1:8000/#removal-test).
2. Choose a scenario. Click **Capture Before**. Perform one action. If possible, click **Capture During** while the garment is visibly being lifted. Then click **Capture After**.
3. Click **Predict removed garment** before selecting the actual outcome. Results use readable garment names. Hover, focus or tap a candidate to see its front photo. The actual-outcome picker also shows a reference photo for the selected garment. Choose the garment that was removed, or **No garment removed**, then click **Score trial**. Use **New trial** to keep the session tally while clearing the frames.
4. Run hanging and folded removals, similar garments, occlusion, and empty-hanger controls. Record first-guess and shortlist hits, false alerts, and cases where the garment was not visible enough to score. Note if an extra capture was needed. The tally resets when leaving Scan; the test neither updates inventory nor adds training examples.

## Results and limits

| Check | Result |
| --- | --- |
| Merged offline suite | 47 Python tests and 5 host C++ motion tests passed. Python byte-compilation, JavaScript syntax and the simulated frontend checks also passed. |
| Physical camera preview | Classic ESP32-CAM, OV2640, AI Thinker pinout, Arduino-ESP32 3.3.2 CameraWebServer. A direct 640 × 480 JPEG decoded, and the local proxy reported fresh MJPEG frames. |
| Physical browser trial | One stationary before/after control completed in Chrome and correctly reported no removal. This validates capture, prediction submission and scoring, but does not establish recognition accuracy. |
| Candidate preview | A Chrome check with mocked prediction output verified readable candidate names, hover, keyboard focus, tap-style toggle and the actual-outcome reference photo. |
| Side-view identification | Front-photo enrollment and synthetic folded matching passed. The first blind physical garment-removal trial is still pending. No top-one or top-three accuracy has been established on real garments. |
| Automatic motion firmware | Built and exercised in host simulations and mocked transports as recorded in [verification](VERIFICATION.md). It was not flashed for the live CameraWebServer check. Physical timing, delivery retries and multi-camera behaviour remain open. |
| Cloud model access | The provider's model lookup accepted the configured credential for `gpt-6.3-astra`, and the local service reported cloud mode with automatic inventory decisions disabled. No images were sent in the access check. |
| Cloud recognition | Structured responses are covered by mock tests. No scored live cloud removal result has been recorded. Image-response compatibility, side-view accuracy, latency and cost still need a live trial. |

For automatic motion tests, follow the [camera handover](../AGENTS.md#camera-testing-and-handover). Apart from the five approved reference crops above, keep wardrobe images, data stores, credentials and camera addresses outside the repository. Record only aggregate results and anonymized failure cases.
