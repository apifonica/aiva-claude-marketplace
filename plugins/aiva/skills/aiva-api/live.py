"""Read the call history events of a call from its WebSocket (StreamCommunicationEvents), with the standard
library only. The client sends no data frames: it opens the socket, reads text frames, answers pings and
stops on close or at a deadline."""
import base64, json, os, socket, ssl, struct, time, urllib.parse

import auth

NORMAL_CLOSE = 1000


class Closed(Exception):
    def __init__(self, code, reason=""):
        super().__init__(f"closed {code} {reason}".strip())
        self.code = code


def _connect(profile_name, profile, path, timeout):
    base = urllib.parse.urlparse(profile.get("base", auth.DEFAULT_BASE))
    port = base.port or (443 if base.scheme == "https" else 80)
    sock = socket.create_connection((base.hostname, port), timeout=timeout)
    if base.scheme == "https":
        sock = ssl.create_default_context().wrap_socket(sock, server_hostname=base.hostname)
    nonce = base64.b64encode(os.urandom(16)).decode()
    headers = {"Host": base.netloc, "Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Key": nonce,
               "Sec-WebSocket-Version": "13", "Authorization": "Bearer " + auth.get_key(profile_name, profile),
               "User-Agent": auth.user_agent(profile)}
    if profile.get("account_sid"):
        headers["X-Account-Sid"] = profile["account_sid"]
    sock.sendall((f"GET {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n").encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("the server closed the connection during the upgrade")
        head += chunk
    head, rest = head.split(b"\r\n\r\n", 1)
    status = int(head.split(b" ", 2)[1])
    if status != 101:
        body = rest.decode(errors="replace")
        try:
            body = json.loads(body)
        except ValueError:
            pass
        return status, body, None
    return 101, None, _Reader(sock, rest)


class _Reader:
    def __init__(self, sock, buf):
        self.sock, self.buf = sock, buf

    def _take(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("connection lost")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send(self, opcode, payload=b""):
        mask = os.urandom(4)
        head = bytes([0x80 | opcode, 0x80 | len(payload)])
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def next_text(self):
        """The next text message; raises Closed on a close frame and socket.timeout at the read timeout."""
        parts = []
        while True:
            b1, b2 = self._take(2)
            opcode, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._take(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._take(8))[0]
            mask = self._take(4) if b2 & 0x80 else None
            data = self._take(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 0x8:
                code = struct.unpack(">H", data[:2])[0] if len(data) >= 2 else 1005
                try:
                    self._send(0x8, data[:2])
                except OSError:
                    pass
                raise Closed(code, data[2:].decode(errors="replace"))
            if opcode == 0x9:
                self._send(0xA, data[:125])
                continue
            if opcode == 0xA:
                continue
            parts.append(data)
            if b1 & 0x80:
                return b"".join(parts).decode()

    def close(self):
        try:
            self._send(0x8, struct.pack(">H", NORMAL_CLOSE))
            self.sock.close()
        except OSError:
            pass


def watch(profile_name, profile, path, seconds, after=-1, retry_every=5):
    """Events with seq > after, read until the stream closes normally or `seconds` pass.
    Returns (events, end) where end is 'ended' (normal close), 'deadline', or an error text.
    While the call has nothing to stream yet, the client connects again every `retry_every` seconds."""
    deadline = time.monotonic() + seconds
    events, seen = [], after
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            return events, "deadline"
        try:
            status, body, reader = _connect(profile_name, profile, path, min(left, 30))
        except (OSError, ConnectionError) as e:
            return events, f"connect failed: {e}"
        if status != 101:
            if status in (404, 409, 425):
                time.sleep(min(retry_every, max(0, deadline - time.monotonic())))
                continue
            return events, f"status {status}: {body}"
        try:
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    return events, "deadline"
                reader.sock.settimeout(left)
                ev = json.loads(reader.next_text())
                if ev.get("seq", seen + 1) > seen:
                    seen = ev.get("seq", seen + 1)
                    events.append(ev)
        except socket.timeout:
            return events, "deadline"
        except Closed as c:
            if c.code == NORMAL_CLOSE:
                if events or after >= 0:
                    return events, "ended"
                time.sleep(min(retry_every, max(0, deadline - time.monotonic())))
                continue
            return events, str(c)
        except (OSError, ConnectionError) as e:
            return events, f"lost: {e}"
        finally:
            reader.close()
