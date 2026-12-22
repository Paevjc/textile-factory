"""Optional hand checks around the existing live garment tracker."""
import asyncio
import json
from contextlib import suppress

from starlette.concurrency import run_in_threadpool

from ..tracking import LiveTracker, SequenceDetector
from . import assets, notify
from .capture import ReachDetector, inspect
from .profile import Profile


class GrinchTracker(LiveTracker):
    """Regular sessions use LiveTracker unchanged. Only explicit arming adds hand checks."""
    def __init__(self, camera, wardrobe):
        super().__init__(camera, wardrobe)
        self.profile = Profile(wardrobe.store.root)
        self.vision = None
        self.sample = None
        self.starting = False
        self.feed = None
        self.reader = None
        self.session = None
        self.phone = False
        self.phone_events = set()
        self.warning = None
        self.pushes = set()
        self.setup = asyncio.Lock()

    @property
    def armed(self):
        return self.enabled and isinstance(self.detector, ReachDetector)

    def status(self):
        return {**super().status(), "background": self.armed and self.feed is not None}

    def require_idle(self):
        if self.starting or self.enabled or (self.task and not self.task.done()):
            raise ValueError("Stop tracking and wait for the current event to finish.")

    async def load_vision(self):
        """No native packages, network calls or downloads during ordinary tracking."""
        if not self.vision:
            try:
                self.vision = await run_in_threadpool(assets.load)
            except Exception:
                raise ValueError("Cannot load the hand detector. Check docs/GRINCH.md.") from None

    def start(self, model=None):
        """Do not let regular tracking borrow an in-progress Grinch session."""
        if self.setup.locked():
            raise ValueError("Wait for Grinch setup to finish.")
        self.sample = None
        return super().start(model)

    def stop(self):
        self.starting = False
        self.phone = False
        self.sample = None
        # Do not collect more frames while an already-sent cloud call finishes.
        if self.reader:
            self.reader.cancel()
        if self.feed and not self.feed.done() and not self.feed.cancelling():
            if self.camera.active is self.session:
                self.camera.stop()
            self.feed.cancel()
        return super().stop()

    async def _consume(self, frames, close):
        """For explicit background use only, replace the browser as stream consumer."""
        try:
            async for _ in frames:
                pass  # CameraManager updates latest and discards older JPEGs.
        finally:
            await close()

    async def _open_feed(self):
        # Allow time for the previous browser stream to finish its normal cleanup.
        for _ in range(60):
            if not self.camera.active or not self.camera.active["stop"]:
                break
            await asyncio.sleep(.05)
        if not self.starting:
            raise ValueError("Arming cancelled.")
        frames, close = await self.camera.open_stream()
        if not self.starting:
            await close()
            raise ValueError("Arming cancelled.")
        self.session = self.camera.active
        self.feed = asyncio.create_task(self._consume(frames, close))
        for _ in range(160):
            if self.camera.latest or self.feed.done() or not self.starting:
                break
            await asyncio.sleep(.05)
        self.camera.preview_frame()

    async def _close_feed(self):
        if self.feed:
            if not self.feed.cancelling():
                self.feed.cancel()
            with suppress(asyncio.CancelledError):
                await self.feed
            self.session = self.feed = None

    async def arm(self, config):
        """Pin the model and consent to a single live session. Never rearm on restart."""
        if self.setup.locked():
            raise ValueError("Grinch setup is already in progress.")
        async with self.setup:
            self.require_idle()
            if not self.wardrobe.model:
                raise ValueError("Enable cloud garment tracking before arming.")
            if not self.profile.ready:
                raise ValueError("Calibrate both hands first.")
            if config.phone and not notify.configured():
                raise ValueError("Phone notifications are not configured.")
            self.starting = True
            self.warning = self.sample = None
            try:
                await self.load_vision()
                if config.background:
                    await self._open_feed()
                if not self.starting:
                    raise ValueError("Arming cancelled.")
                self.detector = ReachDetector()
                self.phone = config.phone
                return super().start(config.model)
            except BaseException:
                self.detector = SequenceDetector()
                self.phone = False
                await self._close_feed()
                raise
            finally:
                self.starting = False

    async def run(self):
        """Clean up on disarm, loss of preview, provider failure or hourly limit."""
        if not isinstance(self.detector, ReachDetector):
            return await super().run()
        self.reader = asyncio.create_task(self.detector.collect(self.camera, self.camera.active))
        try:
            await super().run()
        finally:
            self.reader.cancel()
            with suppress(asyncio.CancelledError):
                await self.reader
            self.reader = None
            if self.message != "Tracking stopped":
                self.warning = "Grinch mode stopped. " + self.message
            self.phone = False
            self.phone_events.clear()
            self.detector = SequenceDetector()
            await self._close_feed()

    async def _analyze(self, area, sequence, changed_at):
        """Keep local views separate from the bounded two- or three-photo request."""
        if not self.armed:
            return await super()._analyze(area, sequence, changed_at)
        # Release the extra JPEGs as soon as the local CPU finishes, even if
        # the garment provider takes much longer to answer.
        comparison = asyncio.create_task(run_in_threadpool(
            inspect, self.vision, self.detector.take(), self.profile.hands))
        await super()._analyze(area, sequence, changed_at)
        try:
            verdict, sample = await comparison
        except Exception:
            # A failed detector cannot invalidate a committed inventory decision.
            self.warning = "Hand comparison failed. Check the local detector."
            verdict, sample = "uncertain", None
        if not self.result or self.result["status"] not in ("review", "removed"):
            return
        try:
            self.profile.record(self.event_id, changed_at, verdict, sample)
            if sample:
                asyncio.get_running_loop().call_later(601, self.profile.expire)
            if self.phone:
                self.phone_events.add(self.event_id)
                self.phone_events.intersection_update(self.profile.checks)
            await self.resolved(self.event_id)
        except (OSError, ValueError):
            self.warning = "Could not save the hand check. Check local storage."

    def _committed(self, key):
        """Re-read the decision because a reviewer may act while hand analysis runs."""
        with self.wardrobe.store.tx() as c:
            row = c.execute("SELECT result FROM live_removals WHERE id=?", (key,)).fetchone()
            if not row:
                return "unchanged", None
            result = json.loads(row["result"])
            garment = c.execute("SELECT color, category FROM garments WHERE id=?",
                                (result.get("garment_id"),)).fetchone()
            return result["status"], " ".join(garment).strip() if garment else "Garment"

    async def resolved(self, key):
        """The event ID ties a hand check to exactly one final garment decision."""
        if key not in self.profile.checks:
            return
        try:
            status, garment = await run_in_threadpool(self._committed, key)
            alert = self.profile.resolve(key, status, garment)
        except Exception:
            self.warning = "Unable to reconcile this hand check with Wardrobe."
            return
        # A late confirmation from an earlier session has no phone permission.
        if alert and key in self.phone_events and self.armed and self.phone:
            task = asyncio.create_task(self._send())
            self.pushes.add(task)
            task.add_done_callback(self.pushes.discard)

    async def _send(self):
        """Never retry a push, send camera data or block the next removal."""
        if self.armed and self.phone and not await run_in_threadpool(notify.notify):
            self.warning = "Phone alert failed. Review the removal in Scan."
