"""Loopback smoke test for a running Mimic Connect --test-only.

Run with Python 3.12: python -B Tests/check_connect.py
Uses the saved avatar frames only. Never launches Connect or requests capture.
"""

import base64
from contextlib import contextmanager
import hashlib
import json
import math
import os
import socket
import struct
import sys
from time import monotonic, sleep


ADDRESS = ("localhost", 8080)
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
FRAME_SIZE = 192 * 144 * 4


def check(ok, reason):
    if not ok:
        raise AssertionError(reason)


class Closed(Exception):
    pass


class Link:
    """Minimal masked WebSocket client, including fragmented preview messages."""

    def __init__(self, sock):
        self.sock = sock
        self.buffer = bytearray()
        self.heartbeat = math.inf

    def upgrade(self, origin=None):
        key = base64.b64encode(os.urandom(16)).decode()
        headers = [
            "GET /connect HTTP/1.1", f"Host: {ADDRESS[0]}:{ADDRESS[1]}",
            "Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Version: 13",
            f"Sec-WebSocket-Key: {key}",
        ]
        if origin:
            headers.append(f"Origin: {origin}")
        self.sock.sendall(("\r\n".join(headers) + "\r\n\r\n").encode())
        deadline = monotonic() + 4
        while b"\r\n\r\n" not in self.buffer:
            check(len(self.buffer) < 16384, "Oversized handshake")
            self.receive_more(deadline)
        head, _, self.buffer = self.buffer.partition(b"\r\n\r\n")
        status, *headers = head.decode("latin1").split("\r\n")
        code = int(status.split()[1])
        if code == 101:
            values = {k.lower(): v.strip() for k, v in (h.split(":", 1) for h in headers)}
            expected = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
            check(values.get("sec-websocket-accept") == expected, "Invalid WebSocket handshake")
        return code

    def send(self, text, opcode=1):
        raw = text.encode() if isinstance(text, str) else text
        check(len(raw) <= 125, "Outgoing test frame too large")
        mask = os.urandom(4)
        payload = bytes(v ^ mask[i % 4] for i, v in enumerate(raw))
        self.sock.sendall(bytes([0x80 | opcode, 0x80 | len(raw)]) + mask + payload)

    def receive_more(self, deadline):
        while True:
            now = monotonic()
            if now >= deadline:
                raise TimeoutError("Timed out waiting for Connect")
            if now >= self.heartbeat:
                self.send("ping")
                self.heartbeat = now + 2
            self.sock.settimeout(min(deadline, self.heartbeat) - now)
            try:
                data = self.sock.recv(65536)
            except socket.timeout:
                continue
            if not data:
                raise Closed("EOF")
            self.buffer.extend(data)
            return

    def read(self, n, deadline):
        while len(self.buffer) < n:
            self.receive_more(deadline)
        data = bytes(self.buffer[:n])
        del self.buffer[:n]
        return data

    def message(self, deadline):
        kind, data = None, bytearray()
        while True:
            first, size = self.read(2, deadline)
            check(not first & 0x70 and size < 128, "Invalid server WebSocket frame")
            opcode = first & 15
            if size in (126, 127):
                fmt = "!H" if size == 126 else "!Q"
                size, = struct.unpack(fmt, self.read(struct.calcsize(fmt), deadline))
            check(size + len(data) <= 2 * FRAME_SIZE, "Oversized Connect message")
            part = self.read(size, deadline)
            if opcode == 8:
                try:
                    self.send(part, 8)
                except OSError:
                    pass
                raise Closed("WebSocket close")
            if opcode == 9:
                self.send(part, 10)
                continue
            if opcode == 10:
                continue
            check(opcode in ((1, 2) if kind is None else (0,)), "Invalid continuation")
            kind = kind or opcode
            data.extend(part)
            if first & 128:
                return data.decode() if kind == 1 else bytes(data)


def refuse_origin():
    with socket.create_connection(ADDRESS, timeout=4) as sock:
        code = Link(sock).upgrade("https://untrusted.invalid")
        check(code == 403, f"Expected Origin refusal, got HTTP {code}")
    print("Passed browser Origin refusal.")


@contextmanager
def session():
    # A disconnected worker may still be shutting down. Never take over a session.
    deadline = monotonic() + 12
    while monotonic() < deadline:
        with socket.create_connection(ADDRESS, timeout=4) as sock:
            link = Link(sock)
            code = link.upgrade()
            check(code == 101, f"WebSocket upgrade returned HTTP {code}")
            link.send("mimic/1 test")
            link.heartbeat = monotonic() + 2
            first = link.message(deadline)
            if first != "error:busy":
                check(first == "native:boot", f"Expected native:boot, got {first!r}"[:120])
                yield link
                return
        sleep(0.25)
    raise TimeoutError("Connect did not release the previous session")


def stop(link):
    link.send("stop")
    link.heartbeat = math.inf
    deadline = monotonic() + 6
    try:
        while True:
            message = link.message(deadline)
            if isinstance(message, str) and message.startswith("error:"):
                check(message == "error:stopped", "Stop rejected: " + message)
    except (Closed, ConnectionResetError):
        return


def packet(message):
    if isinstance(message, bytes):
        check(len(message) == FRAME_SIZE, f"Unexpected preview size {len(message)}")
        check(message[3::4] == b"\xff" * (FRAME_SIZE // 4), "Expected opaque RGBA test image")
        check(len(set(message[::4])) > 1, "Received blank preview")
        return "preview"
    if message.startswith("native:"):
        check(message in ("native:center", "native:searching", "native:live"), message)
        return message
    kind, _, body = message.partition(":")
    if kind == "devices":
        names = json.loads(body)
        check(isinstance(names, list) and len(names) == 1 and "Test frame" in names[0],
              "Expected the test frame as the only device")
        return kind
    if message.startswith("["):
        kind, body = "motion", message
    check(kind in ("stats", "motion", "hands"), f"Unexpected message {message[:100]!r}")
    values = json.loads(body)
    check(isinstance(values, list) and all(type(x) in (int, float) and math.isfinite(x) for x in values),
          f"Invalid {kind} numbers")
    if kind == "stats":
        check(len(values) == 16 and all(0 <= x <= 1 for x in values[2:8] + values[11:14]) and
              all(-1 <= x <= 1 for x in values[8:11] + values[14:]), "Invalid stats")
        if values[2] == 1 and values[0] > 0 and values[1] > 0:
            return "calibrated"
    elif kind == "hands":
        check(len(values) == 54 and all(-1 <= x <= 1 for x in values), "Invalid hand joints")
    else:
        check(len(values) in (14, 26), f"Unexpected motion length {len(values)}")
        if len(values) == 26:
            return "arms" if values[0] == values[13] == 1 else "idle arms"
        return "speech" if values[3] > 0.1 else "face"
    return kind


def wait_for(link, *wanted, private=False):
    missing = set(wanted)
    deadline = monotonic() + 30
    while missing:
        try:
            event = packet(link.message(deadline))
        except (TimeoutError, Closed) as exc:
            raise AssertionError(f"{exc}. Still waiting for {sorted(missing)}") from exc
        check(not private or event not in ("preview", "devices"), "Preview or devices leaked while off")
        missing.discard(event)


def presence(expected):
    with socket.create_connection(ADDRESS, timeout=4) as sock:
        link = Link(sock)
        check(link.upgrade() == 101, "Status upgrade failed")
        link.send("mimic/1 status")
        deadline = monotonic() + 4
        reply = link.message(deadline)
        check(reply == expected, f"Unexpected discovery response {reply!r}"[:100])
        try:
            link.message(deadline)
        except Closed:
            return
        raise AssertionError("Discovery returned more than one message")


def main():
    refuse_origin()
    presence("mimic/1 ready")
    with session() as link:
        presence("error:busy")
        print("Passed camera-free discovery and active session protection.")
        link.send("401\n614\n621\n623\n625\n627\n610")
        wait_for(link, "native:live", "arms", "hands", "calibrated", "speech", "preview", "devices")
        print("Passed live avatar, motion, speech, hand joints, stats, devices and RGBA preview.")
        # Recenter gives an ordered boundary after any frames already in flight.
        link.send("400\n611")
        wait_for(link, "native:center")
        wait_for(link, "native:live", "calibrated", "speech", private=True)
        stop(link)
        print("Passed preview opt-out, recalibration and stop.")
    with session() as link:
        link.send("614\n610")
        wait_for(link, "native:live", "arms", "hands", "calibrated", private=True)
        # Intentionally drop TCP without a WebSocket close frame or stop command.
    print("Passed fresh session with preview disabled by default.")
    with session() as link:
        link.send("610")
        wait_for(link, "native:live", "speech", private=True)
        stop(link)
    print("Passed reconnect after abrupt client disconnect and final stop.")


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError, Closed, ValueError) as error:
        sys.exit(f"Connect check failed: {error}")
