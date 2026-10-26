"""Audio bus: 16 kHz mono PCM16 in 20 ms frames between the agent side and the far end of one call.

The simulation is discrete-event, so an utterance is put on the bus in one go: ``AudioBus.transmit`` runs the
direction's degradation chain (noise, line codec), cuts the result into 20 ms frames, drops lost packets, hands
every frame to subscribers (e.g. a WebSocket transport) and records it, and returns what the receiver gets.

Directions: ``down`` = far end -> agent (callee speech, IVR, tones), ``up`` = agent -> far end.

A stdlib WebSocket transport (RFC 6455; no ``websockets`` dependency) lets an external voice agent take part:
``WSServer`` accepts connections, ``ws_connect`` is a minimal client (used by tests and as a reference client).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import queue
import socket
import struct
import threading
import wave
from typing import Callable
from urllib.parse import urlparse

import numpy as np

SR = 16000  # samples per second
FRAME = 320  # samples per 20 ms frame
FRAME_S = FRAME / SR
FRAME_BYTES = FRAME * 2


def to_float(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype="<i2").astype(np.float64) / 32768.0


def to_pcm(x: np.ndarray) -> bytes:
    return (np.clip(x, -1.0, 32767 / 32768) * 32768.0).astype("<i2").tobytes()


def silence(seconds: float) -> bytes:
    return bytes(2 * int(round(seconds * SR)))


def pad_to_frames(pcm: bytes) -> bytes:
    rem = len(pcm) % FRAME_BYTES
    return pcm + bytes(FRAME_BYTES - rem) if rem else pcm


def frames(pcm: bytes) -> list[bytes]:
    pcm = pad_to_frames(pcm)
    return [pcm[i:i + FRAME_BYTES] for i in range(0, len(pcm), FRAME_BYTES)]


def duration(pcm: bytes) -> float:
    return len(pcm) / 2 / SR


def wav_bytes(channels: list[np.ndarray], sr: int = SR) -> bytes:
    """Interleave float channels (equal length) into a PCM16 WAV."""
    n = max((len(c) for c in channels), default=0)
    data = np.zeros((n, len(channels)))
    for i, c in enumerate(channels):
        data[:len(c), i] = c
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(len(channels))
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(data, -1, 32767 / 32768) * 32768).astype("<i2").tobytes())
    return buf.getvalue()


def read_wav(data: bytes) -> tuple[np.ndarray, int]:
    """(samples x channels float array, sample rate)."""
    with wave.open(io.BytesIO(data), "rb") as w:
        sr, ch = w.getframerate(), w.getnchannels()
        raw = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32768
    return raw.reshape(-1, ch), sr


# -- the bus -------------------------------------------------------------------------------------

Subscriber = Callable[[str, bytes, float, dict], None]  # (direction, frame, sim time, meta)


class AudioBus:
    """One per call. ``recorder(direction, t, pcm)`` stores what was on the line."""

    def __init__(self, call_id: str, recorder: Callable[[str, float, bytes], None] | None = None):
        self.call_id = call_id
        self.recorder = recorder
        self.subscribers: list[Subscriber] = []
        self.frames_sent = {"down": 0, "up": 0}
        self.frames_lost = {"down": 0, "up": 0}

    def subscribe(self, fn: Subscriber) -> None:
        self.subscribers.append(fn)

    def transmit(self, direction: str, pcm: bytes, t: float, chain: Callable[[np.ndarray], np.ndarray] | None = None,
                 lost: np.ndarray | None = None, meta: dict | None = None, record: bytes | None = None) -> bytes:
        """Send ``pcm`` starting at sim time ``t``; returns the received audio (same length, frame-padded).

        ``chain`` degrades the whole utterance (noise, codec); ``lost`` is a boolean mask over frames (packet loss,
        lost frames arrive as silence); ``record`` overrides what is recorded (default: the received audio)."""
        x = to_float(pad_to_frames(pcm))
        if chain is not None and len(x):
            x = chain(x)
        out = to_pcm(x)
        fr = frames(out)
        if lost is not None and len(fr):
            mask = np.asarray(lost[:len(fr)], dtype=bool)
            fr = [bytes(FRAME_BYTES) if i < len(mask) and mask[i] else f for i, f in enumerate(fr)]
            self.frames_lost[direction] += int(mask.sum())
        self.frames_sent[direction] += len(fr)
        meta = dict(meta or {}, call=self.call_id)
        for i, f in enumerate(fr):
            for fn in self.subscribers:
                fn(direction, f, t + i * FRAME_S, meta)
        received = b"".join(fr)
        if self.recorder is not None:
            self.recorder(direction, t, received if record is None else record)
        return received


# -- WebSocket transport (stdlib, RFC 6455) -------------------------------------------------------

_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0x1, 0x2, 0x8, 0x9, 0xA


class WSConnection:
    """A WebSocket connection over a blocking socket. Clients mask their frames, servers don't."""

    def __init__(self, sock: socket.socket, client: bool):
        self.sock, self.client = sock, client
        self.closed = False
        self._lock = threading.Lock()
        self._buf = b""

    def _read(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("socket closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def send(self, data: bytes | str) -> None:
        op = OP_TEXT if isinstance(data, str) else OP_BINARY
        self._send_frame(op, data.encode() if isinstance(data, str) else data)

    def send_json(self, obj: dict) -> None:
        self.send(json.dumps(obj))

    def _send_frame(self, op: int, payload: bytes) -> None:
        head = bytes([0x80 | op])
        mask_bit = 0x80 if self.client else 0
        n = len(payload)
        if n < 126:
            head += bytes([mask_bit | n])
        elif n < 65536:
            head += bytes([mask_bit | 126]) + struct.pack(">H", n)
        else:
            head += bytes([mask_bit | 127]) + struct.pack(">Q", n)
        if self.client:
            key = os.urandom(4)
            head += key
            payload = bytes(b ^ key[i % 4] for i, b in enumerate(payload)) if n < 4096 else (
                np.frombuffer(payload, np.uint8) ^ np.resize(np.frombuffer(key, np.uint8), n)).tobytes()
        with self._lock:
            self.sock.sendall(head + payload)

    def recv(self) -> bytes | str | None:
        """Next text (str) or binary (bytes) message; None once the peer closed."""
        message, op0 = b"", None
        while True:
            try:
                b0, b1 = self._read(2)
            except (ConnectionError, OSError):
                self.closed = True
                return None
            fin, op, masked, n = b0 & 0x80, b0 & 0x0F, b1 & 0x80, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            key = self._read(4) if masked else None
            payload = self._read(n)
            if key:
                payload = (np.frombuffer(payload, np.uint8) ^ np.resize(np.frombuffer(key, np.uint8), n)).tobytes()
            if op == OP_CLOSE:
                self.closed = True
                try:
                    self._send_frame(OP_CLOSE, b"")
                except OSError:
                    pass
                return None
            if op == OP_PING:
                self._send_frame(OP_PONG, payload)
                continue
            if op == OP_PONG:
                continue
            if op0 is None:
                op0 = op
            message += payload
            if fin:
                return message.decode() if op0 == OP_TEXT else message

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            try:
                self._send_frame(OP_CLOSE, b"")
            except OSError:
                pass
        try:
            self.sock.close()
        except OSError:
            pass


def _handshake_response(request: bytes) -> bytes:
    headers = {}
    for line in request.decode("latin-1").split("\r\n")[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    key = headers.get("sec-websocket-key")
    if not key or headers.get("upgrade", "").lower() != "websocket":
        raise ConnectionError("not a websocket upgrade request")
    accept = base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest()).decode()
    return ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode()


def _read_http_head(sock: socket.socket) -> tuple[bytes, bytes]:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("closed during handshake")
        data += chunk
    head, rest = data.split(b"\r\n\r\n", 1)
    return head, rest


class WSServer:
    """Accepts external voice agents on ``ws://host:port/``; connections queue up in ``connections``."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.sock.listen(8)
        self.host, self.port = self.sock.getsockname()[:2]
        self.connections: "queue.Queue[WSConnection]" = queue.Queue()
        self._stop = False
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"ws://{self.host}:{self.port}/"

    def _accept_loop(self) -> None:
        while not self._stop:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            try:
                head, rest = _read_http_head(conn)
                conn.sendall(_handshake_response(head))
                ws = WSConnection(conn, client=False)
                ws._buf = rest
                self.connections.put(ws)
            except (ConnectionError, OSError):
                conn.close()

    def accept(self, timeout: float | None = 10.0) -> WSConnection:
        return self.connections.get(timeout=timeout)

    def close(self) -> None:
        self._stop = True
        try:
            self.sock.close()
        except OSError:
            pass


def ws_connect(url: str, timeout: float = 10.0) -> WSConnection:
    """Minimal client: ``ws_connect("ws://127.0.0.1:8765/")``."""
    u = urlparse(url)
    sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
    sock.settimeout(None)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall((f"GET {u.path or '/'} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
                  f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    head, rest = _read_http_head(sock)
    expected = base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest()).decode()
    if b" 101 " not in head.split(b"\r\n")[0] or expected.encode() not in head:
        raise ConnectionError(f"websocket handshake failed: {head[:200]!r}")
    ws = WSConnection(sock, client=True)
    ws._buf = rest
    return ws
