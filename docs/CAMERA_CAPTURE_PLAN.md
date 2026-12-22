# Camera capture plan

Give each camera a fixed view. A single view can contain a rail and a shelf. When they are in separate locations, use two cameras with independent baselines. Both use the same garment catalog and require no manual storage zones. The [classic ESP32-CAM firmware](../firmware/README.md#classic-esp32-cam) implements this mode. Manual capture and periodic upload remain separate options.

## How many photos?

| Occasion | Camera or phone | What goes to the backend |
|---|---|---|
| Register a garment | Take one clear phone photo of the whole item. Add another view only if it helps tell similar items apart. | One setup photo per item by default. |
| Aim a camera | Take one clear picture of that area after the view settles. | Keep this starting view on the device until a change occurs. |
| Nothing changes | Take one fresh frame every five seconds and compare it locally. | Nothing. Discard the extra frame. |
| Something moves | Keep the view before movement and the first changed image. Check every 500 ms during the burst. | Nothing yet. |
| The scene returns to its starting state | Discard the temporary samples. | Nothing. No inventory action. |
| A change remains | Select the before and after views. Include a useful movement frame if available. | One ordered batch of two or three photos for that area. |
| A drawer is outside the camera view | Take a phone photo of the open drawer when convenient. | One manual scan. Keep items hidden under a stack in the catalog. |

At five-second intervals, one idle camera makes **17,280 scheduled checks per day** if it runs continuously. Two cameras make 34,560. These counts refer to comparisons. The driver may discard a queued sensor frame to get a fresh one. Bursts add samples and uploads pause sampling. Ten lasting changes across the two areas would produce 10 cloud analysis requests and 20–30 selected scene images, excluding setup, manual scans, context images and retries. Offline mode makes zero model requests.

## Example with a shirt on the rail

The times below illustrate the two-second settling period. Keep the camera aimed at the clothes.

| Elapsed time | Rail camera | Shelf camera |
|---|---|---|
| 0 s | Save the settled view with the blue shirt on its hanger. | Save the settled shelf view. |
| 5 s | The rail is unchanged. Discard the sample. | No change. |
| 10 s | The shirt is moving. Keep a clear view of the removal if possible. | No change. |
| 10.5–12 s | Check twice per second. The remaining clothes stop moving at 12 s. | Continue the five-second schedule. |
| 14 s | After two stable seconds, send the before, movement and after views together. | No upload. |

If the camera misses the movement, two views can establish that the scene changed. A missing shirt alone cannot establish that it was removed. Ask for confirmation if its location is unclear. If the entire action happens between checks, even the change may be missed. Test this case before choosing the final idle interval.

## Device and backend behavior

1. Pair each camera separately. Retain a distinct baseline for each camera. Re-establish it after the camera moves. Phone scans should never replace a fixed camera's baseline. If cloud analysis finds the views incomparable, removal and count proposals go to review.
2. Decode each VGA JPEG at 80 × 60. Subtract the median brightness shift and count pixels that differ by more than 22 gray levels. A change affecting at least 3% starts a burst. These are starting values pending physical tests. A covered lens or a burst that lasts 15 seconds triggers a 15-second cooldown.
3. When the view settles, compare it with the original baseline. For a lasting change, send the selected frames in chronological order with one area ID, capture ID and time. Retry a failed delivery with the same ID, time and images. Advance the baseline after acknowledgment.
4. In cloud mode, Astra compares the sequence with the catalog. The backend checks the proposed action, evidence, confidence and timestamps before updating the database. Additions, sightings and counts require the settled view. Automatic removals require a distinct middle frame showing the identified garment leaving. Uncertain proposals go to passive review. Only user confirmation creates wear history.

Changing the scene and changing the inventory are separate decisions. For example, moving a shirt from the rail to a shelf can trigger both cameras. A clear sighting on the shelf updates the same garment record. An older rail event must not undo the newer shelf sighting.

## How the app processes photos

| Existing path | Current behavior |
|---|---|
| [Reference firmware](../firmware/wardrobe_camera/wardrobe_camera.ino) | XIAO ESP32-S3 Sense pin map. Sends a single JPEG, then waits 60 seconds. It does not check for motion. |
| [Automatic camera](../firmware/esp32cam_motion/esp32cam_motion.ino) | Classic ESP32-CAM with OV2640 and PSRAM. One area per device. |
| [Live camera](../textile/camera.py) | One local viewer with an explicit snapshot. Preview does not trigger analysis. |
| [Events API](../textile/motion.py) | `POST /api/camera/{area_id}/events` accepts two or three ordered JPEGs and a session token valid for that area only. |
| [Capture API](../textile/api.py) | `POST /api/camera/{area_id}` takes one JPEG. `POST /api/captures` takes one to four ordered images for manual scans. |
| [Capture processing](../textile/service.py) | Automatic events include their own baseline. Other captures can use the latest earlier processed photo from that area. |
| [Astra adapter](../textile/models.py) | Includes available catalog and pending-review reference images. Cloud processing requires explicit configuration. Automatic changes require a configured confidence cutoff and supporting evidence. |

**Count the model inputs separately.** With three scene images including the baseline, ten garment references and two pending review images, automatic capture sends **15 images in one request** before counting confirmed alternate views. Each garment can add up to two of those views. No extra prior is added. Check the cost with a representative catalog.

## Checks before enabling automation

- Run the rail and shelf together. Moving one garment on the rail should leave the shelf quiet.
- Try a fast removal, a shirt taken off its hanger, an empty hanger returned, a bulk return and a browse without removal. Count missed actions, false updates and requests for review.
- Turn a light on, briefly block the lens and rearrange a folded stack. Check for repeated uploads and false removals.
- Repeat one batch after a timeout. Expect one inventory event. Deliver an older rail event after a newer shelf return and verify the newer location survives.
- Measure frame freshness, peak memory, upload latency and actual model input counts before choosing a threshold or cost budget. No live preview should be sent to the model.
