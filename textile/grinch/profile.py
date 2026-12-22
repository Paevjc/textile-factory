"""Private owner measurements and a bounded history, isolated per catalog."""
import hashlib
import json
import math
import os
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from .hands import FEATURE_COUNT, MIN_SAMPLES

SIDES = ("left", "right")
MAX_EXAMPLES = 40
MAX_CHECKS = 50


def profile_path(root):
    """Keep owner data out of the checkout, image routes and catalog backups."""
    key = hashlib.sha256(os.fsencode(root.resolve())).hexdigest()
    base = Path(os.getenv("LOCALAPPDATA") or Path.home())
    return base / ".textile-grinch" / (key + ".json")


class Profile:
    """Single-worker state. Only the event loop mutates it, never detector threads."""
    def __init__(self, root):
        self.path = profile_path(root)
        self.clear()
        if not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for side in SIDES:
                for vector in data["hands"][side][-MAX_EXAMPLES:]:
                    if (len(vector) != FEATURE_COUNT
                            or not all(math.isfinite(v) and .2 < v < 2.5 for v in vector)):
                        raise ValueError("Invalid hand measurement")
                    self.hands[side].append(tuple(vector))
            for event in data["checks"][:MAX_CHECKS]:
                if event["verdict"] not in ("match", "mismatch", "uncertain"):
                    raise ValueError("Invalid hand check")
                self.checks[event["id"]] = {k: event[k] for k in
                    ("id", "at", "garment", "verdict", "feedback")}
        except (ValueError, KeyError, TypeError, OSError, OverflowError):
            # A damaged profile must not disable the normal wardrobe application.
            self.clear()
            self.error = "Cannot read the Grinch profile. Reset it before enrolling."

    def clear(self):
        self.hands = {side: [] for side in SIDES}
        self.checks = {}
        self.candidates = {}
        self.error = None

    def reset(self):
        """Delete saved data and outstanding feedback samples together."""
        self.path.unlink(missing_ok=True)
        self.clear()

    @property
    def ready(self):
        return not self.error and all(len(v) >= MIN_SAMPLES for v in self.hands.values())

    def save(self, hands, checks):
        """An interrupted write cannot truncate a previously confirmed profile."""
        if self.error:
            raise ValueError(self.error)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as tmp:
            target = Path(tmp.name)
        try:
            target.write_text(json.dumps({"hands": hands, "checks": list(checks.values())},
                                         allow_nan=False), encoding="utf-8")
            target.replace(self.path)
        finally:
            target.unlink(missing_ok=True)
        self.hands, self.checks = hands, checks

    def updated(self, sample):
        """Retain a finite set of explicitly confirmed examples on each side."""
        side = sample.side
        examples = self.hands[side]
        if sample.features in examples:
            raise ValueError("Already saved this hand sample. Try another pose.")
        return {**self.hands, side: (examples + [sample.features])[-MAX_EXAMPLES:]}

    def expire(self):
        """Unconfirmed vectors live only in memory, for at most ten minutes."""
        self.candidates = {k: item for k, item in self.candidates.items()
                           if item[0] > time.monotonic() and k in self.checks}

    def events(self):
        self.expire()
        return [dict(item, can_learn=key in self.candidates)
                for key, item in self.checks.items() if item["garment"] is not None]

    def record(self, key, at, verdict, sample):
        """Hide hand checks until the inventory decision confirms a removal."""
        if key in self.checks:
            return
        event = dict(id=key, at=at, garment=None, verdict=verdict, feedback=None)
        checks = {key: event, **dict(list(self.checks.items())[:MAX_CHECKS-1])}
        self.save(self.hands, checks)
        if sample and sample.features not in self.hands[sample.side]:
            self.candidates[key] = (time.monotonic() + 600, sample)
        self.expire()

    def resolve(self, key, status, garment):
        """Only the first committed removal can promote this check to an alert."""
        event = self.checks.get(key)
        if not event or event["garment"] is not None or status == "review":
            return False
        checks = self.checks.copy()
        if status == "removed":
            checks[key] = dict(event, garment=garment)
        else:
            del checks[key]
            self.candidates.pop(key, None)
        self.save(self.hands, checks)
        return status == "removed" and event["verdict"] == "mismatch"

    def feedback(self, key, choice):
        """One-shot local correction. No other profile or inventory is updated."""
        self.expire()
        event = self.checks.get(key)
        if not event or event["garment"] is None or event["feedback"]:
            raise ValueError("This hand check is no longer awaiting feedback.")
        hands = self.hands
        if choice == "mine" and key in self.candidates:
            sample = self.candidates[key][1]
            if sample.features not in hands[sample.side]:
                hands = self.updated(sample)
        self.save(hands, {**self.checks, key: dict(event, feedback=choice)})
        self.candidates.pop(key, None)
