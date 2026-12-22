"""Single-viewer local ESP32 CameraWebServer adapter.

Live frames are held in memory only. Only an explicit snapshot goes through
the wardrobe ingestion and (when enabled) cloud inference pipeline.
"""
import ipaddress
import time
import anyio
from dataclasses import dataclass
from email.message import Message

import httpx
from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID

from .schemas import now
from .service import MAX_BYTES, jpeg

PRIVATE_LANS = tuple(ipaddress.ip_network(net) for net in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"
))
MAX_HEADER = 8192
MAX_FRAME_AGE = 5.0

class CameraConnection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ip: str = Field(max_length=15)
    area_id: str = Field(default="auto", min_length=1, max_length=100)

class CameraSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capture_id: UUID

class CameraError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status

def private_ip(value):
    """Only literal RFC1918 addresses; never accept URLs, DNS, or arbitrary ports."""
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        raise CameraError("Enter the camera's private IPv4 address (no URL or port).", 400) from None
    if not any(address in net for net in PRIVATE_LANS):
        raise CameraError("Use a private LAN camera address (10.x, 172.16–31.x, or 192.168.x).", 400)
    return str(address)

def stream_boundary(content_type):
    message = Message()
    message["content-type"] = content_type
    boundary = message.get_param("boundary")
    if message.get_content_type() != "multipart/x-mixed-replace" or not boundary:
        raise CameraError("Camera did not return an MJPEG stream.")
    try:
        value = boundary.encode("ascii")
    except UnicodeError:
        raise CameraError("Invalid stream boundary.") from None
    if not 1 <= len(value) <= 70 or any(c < 33 or c > 126 for c in value):
        raise CameraError("Invalid stream boundary.")
    return b"--" + value

def check_jpeg(raw):
    if not 4 <= len(raw) <= MAX_BYTES or not raw.startswith(b"\xff\xd8") or not raw.endswith(b"\xff\xd9"):
        raise CameraError("Camera returned an invalid or oversized JPEG.")
    return raw

class MjpegParser:
    """Incremental Content-Length parser for Espressif's MJPEG stream."""
    def __init__(self, boundary):
        self.boundary = boundary
        self.buffer = bytearray()
        self.length = None
        self.ended = False

    def feed(self, chunk):
        if self.ended:
            return
        self.buffer.extend(chunk)
        while True:
            if self.length is None:
                i = self.buffer.find(self.boundary)
                if i < 0:
                    if len(self.buffer) > MAX_HEADER:
                        raise CameraError("Invalid MJPEG framing.")
                    return
                if i > MAX_HEADER:
                    raise CameraError("Invalid MJPEG framing.")
                if i:
                    del self.buffer[:i]
                rest = bytes(self.buffer[len(self.boundary):len(self.boundary)+2])
                if len(rest) < 2:
                    return
                if rest == b"--":
                    self.ended = True
                    self.buffer.clear()
                    return
                if rest != b"\r\n":
                    raise CameraError("Invalid MJPEG boundary.")
                end = self.buffer.find(b"\r\n\r\n", len(self.boundary)+2)
                if end < 0:
                    if len(self.buffer) > MAX_HEADER:
                        raise CameraError("MJPEG headers too large.")
                    return
                if end > MAX_HEADER:
                    raise CameraError("MJPEG headers too large.")
                headers = {}
                for line in self.buffer[len(self.boundary)+2:end].split(b"\r\n"):
                    if b":" not in line:
                        raise CameraError("Malformed MJPEG header.")
                    key, value = line.split(b":", 1)
                    key = bytes(key).strip().lower()
                    if key in headers:
                        raise CameraError("Duplicate MJPEG header.")
                    headers[key] = bytes(value).strip()
                size = headers.get(b"content-length", b"")
                if (headers.get(b"content-type", b"").lower() != b"image/jpeg"
                        or not size.isdigit() or len(size) > 8 or not 4 <= int(size) <= MAX_BYTES):
                    raise CameraError("Unsupported or oversized MJPEG frame.")
                self.length = int(size)
                del self.buffer[:end+4]
            if len(self.buffer) < self.length:
                return
            frame = bytes(self.buffer[:self.length])
            del self.buffer[:self.length]
            self.length = None
            yield check_jpeg(frame)

@dataclass(frozen=True)
class Frame:
    image: bytes
    captured_at: str
    received: float

class CameraManager:
    """Runtime-only configuration, with a bounded latest frame and one retry."""
    def __init__(self, transport=None):
        self.transport = transport
        self.ip = None
        self.area_id = None
        self.latest = None
        self.retry = None
        self.active = None
        self.connecting = False
        self.processing = False
        self.error = None

    def client(self):
        return httpx.AsyncClient(
            transport=self.transport, trust_env=False, follow_redirects=False,
            timeout=httpx.Timeout(8.0, connect=4.0),
            headers={"Accept-Encoding": "identity"},
        )

    def status(self):
        fresh = self.active is not None and not self.active["stop"] and self.latest is not None and time.monotonic()-self.latest.received <= MAX_FRAME_AGE
        return {"connected": self.ip is not None, "area_id": self.area_id,
                "streaming": self.active is not None and not self.active["stop"],
                "frame_ready": bool(fresh), "last_frame_at": self.latest.captured_at if self.latest else None,
                "processing": self.processing, "error": self.error}

    async def read_jpeg(self, ip):
        try:
            with anyio.fail_after(12):
                async with self.client() as client:
                    async with client.stream("GET", f"http://{ip}/capture") as response:
                        if response.status_code != 200 or response.headers.get("content-type", "").split(";")[0].strip().lower() != "image/jpeg":
                            raise CameraError("Camera /capture did not return JPEG. Check CameraWebServer firmware.")
                        if response.headers.get("content-encoding", "identity").lower() != "identity":
                            raise CameraError("Compressed HTTP responses are not supported.")
                        raw = bytearray()
                        async for chunk in response.aiter_raw(chunk_size=65536):
                            raw.extend(chunk)
                            if len(raw) > MAX_BYTES:
                                raise CameraError("Camera snapshot exceeds the image size limit.")
            raw = check_jpeg(bytes(raw))
            return Frame(raw, now(), time.monotonic())
        except (httpx.HTTPError, TimeoutError):
            raise CameraError("Camera unreachable or timed out. Check its IP and Wi-Fi network.") from None

    async def connect(self, ip, area_id):
        ip = private_ip(ip)
        if self.active or self.connecting or self.processing:
            raise CameraError("Stop the active preview or wait for processing before reconnecting.", 409)
        self.connecting = True
        self.ip = self.area_id = self.latest = self.retry = self.error = None
        try:
            probe = await self.read_jpeg(ip)
            # Decode once to reject non-images; connection checks never write to disk.
            try:
                jpeg(probe.image)
            except (ValueError, OSError):
                raise CameraError("Camera snapshot is not a supported image.") from None
            self.ip, self.area_id = ip, area_id
            self.latest = self.retry = None
            self.error = None
            return self.status()
        finally:
            self.connecting = False

    def disconnect(self):
        if self.connecting or self.processing:
            raise CameraError("Wait for the current operation to finish.", 409)
        if self.active:
            self.active["stop"] = True
        self.ip = self.area_id = self.latest = self.retry = self.error = None
        return self.status()

    def stop(self):
        if self.active:
            self.active["stop"] = True
        self.latest = None
        return self.status()

    async def open_stream(self):
        if not self.ip:
            raise CameraError("Connect the camera first.", 409)
        if self.active or self.connecting or self.processing:
            raise CameraError("Another camera operation is active. Wait a moment or close the other preview.", 409)
        session = {"stop": False}
        self.active, self.latest, self.error = session, None, None
        client = self.client()
        response = None

        async def close():
            # Idempotent cleanup, including browser disconnect.
            if self.active is session:
                self.active = None
                self.latest = None
            with anyio.CancelScope(shield=True):
                try:
                    if response is not None:
                        await response.aclose()
                finally:
                    await client.aclose()

        try:
            response = await client.send(client.build_request("GET", f"http://{self.ip}:81/stream"), stream=True)
            if response.status_code != 200:
                raise CameraError("Camera /stream is unavailable. Check port 81 and stop other viewers.")
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise CameraError("Compressed HTTP responses are not supported.")
            parser = MjpegParser(stream_boundary(response.headers.get("content-type", "")))
        except BaseException as exc:
            await close()
            if isinstance(exc, httpx.HTTPError):
                self.error = "Camera stream unavailable or timed out."
                raise CameraError(self.error) from None
            if isinstance(exc, CameraError):
                self.error = str(exc)
            raise

        async def frames():
            try:
                # Do not buffer the entire stream; proxy only valid JPEG parts.
                async for chunk in response.aiter_raw():
                    if session["stop"]:
                        break
                    # Bound each parser feed even if transport emits a large chunk.
                    for start in range(0, len(chunk), 65536):
                        for raw in parser.feed(chunk[start:start+65536]):
                            if session["stop"]:
                                return
                            self.latest = Frame(raw, now(), time.monotonic())
                            yield (b"--textileframe\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                   + str(len(raw)).encode() + b"\r\n\r\n" + raw + b"\r\n")
                    if parser.ended:
                        break
                if not session["stop"]:
                    self.error = "Camera stream ended. Start preview again."
            except (httpx.HTTPError, CameraError):
                if not session["stop"]:
                    self.error = "Camera stream interrupted or invalid. Check Wi-Fi and restart preview."
            finally:
                await close()

        return frames(), close

    def preview_frame(self):
        if not self.active or self.active["stop"] or not self.latest or time.monotonic()-self.latest.received > MAX_FRAME_AGE:
            raise CameraError("No fresh preview frame. Start preview or wait for the feed.", 409)
        return self.latest

    async def snapshot(self, capture_id):
        """Reserve one capture; caller must call finish_snapshot in finally."""
        if not self.ip or self.connecting:
            raise CameraError("Connect the camera first.", 409)
        if self.processing:
            raise CameraError("A snapshot is already processing.", 409)
        self.processing = True
        try:
            if self.retry and self.retry[0] == capture_id:
                return self.retry[1], self.retry[2]
            if self.active:
                frame = self.preview_frame()
            else:
                frame = await self.read_jpeg(self.ip)
            self.retry = (capture_id, self.area_id, frame)
            return self.area_id, frame
        except BaseException:
            self.processing = False
            raise

    def finish_snapshot(self, success):
        if success:
            self.retry = None
        self.processing = False
