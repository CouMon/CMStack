"""Opt-in bounded HTTP transport with pinned addresses and no redirect/proxy support."""

import http.client
import ipaddress
import json
import multiprocessing
import os
import re
import socket
import ssl
import time
from urllib.parse import urlsplit


class OutboundError(Exception):
    def __init__(self, code, retryable=False):
        self.code, self.retryable = code, retryable
        super().__init__(code)


class PinnedConnection(http.client.HTTPConnection):
    def close(self):
        # HTTP/1.0 may ask HTTPConnection to close before the body has been consumed.
        # The outer transport owns this socket until the bounded body read completes.
        self.sock = None
        super().close()


def secret(reference):
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", reference or ""):
        raise OutboundError("invalid_secret_reference")
    value = os.environ.get(reference)
    if not value or len(value) > 4096 or "\r" in value or "\n" in value:
        raise OutboundError("secret_unavailable")
    return value


def destination(url, allow_local_test=False):
    try:
        parsed = urlsplit(url)
        local = allow_local_test and os.environ.get("CM_ENV") == "test"
        if (parsed.username or parsed.password or parsed.fragment or not parsed.hostname
                or "\\" in url or any(ord(c) <= 32 for c in url)):
            raise ValueError()
        if parsed.scheme != "https" and not (local and parsed.scheme == "http"):
            raise ValueError()
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not local and port != 443:
            raise ValueError()
        addresses = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
        if not addresses:
            raise ValueError()
        for _, _, _, _, address in addresses:
            ip = ipaddress.ip_address(address[0])
            if local:
                if not ip.is_loopback:
                    raise ValueError()
            elif not ip.is_global or ip.is_multicast or ip.is_unspecified:
                raise ValueError()
        return parsed, addresses
    except (ValueError, OSError):
        raise OutboundError("destination_rejected") from None


def transport_child(sender, args, parent_pid):
    try:
        if __import__("sys").platform == "linux":
            import ctypes
            import signal

            if ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
                raise OutboundError("transport_unavailable")
            if os.getppid() != parent_pid:
                return
        sender.send((True, _post_json(**args)))
    except OutboundError as exc:
        sender.send((False, (exc.code, exc.retryable)))
    except BaseException:
        sender.send((False, ("remote_unavailable", True)))
    finally:
        sender.close()


def post_json(url, payload, *, headers=None, timeout=15, max_response=1048576,
              allow_local_test=False):
    """Bound the whole request, including DNS and slow response headers.

    A short-lived child prevents uninterruptible resolver/socket threads from
    outliving the deadline. It belongs to the caller's application cgroup.
    """
    if not 0 < timeout <= 120 or not 1 <= max_response <= 4194304:
        raise OutboundError("invalid_transport_limits")
    # Fail before starting a process for oversized/non-JSON requests.
    if len(json.dumps(payload, allow_nan=False, separators=(",", ":")).encode()) > 1048576:
        raise OutboundError("request_too_large")
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    args = dict(url=url, payload=payload, headers=headers, timeout=timeout,
                max_response=max_response, allow_local_test=allow_local_test)
    process = context.Process(target=transport_child, args=(sender, args, os.getpid()))
    started = time.monotonic()
    try:
        process.start()
        sender.close()
        if not receiver.poll(max(0, timeout - (time.monotonic() - started))):
            raise OutboundError("remote_timeout", True)
        try:
            okay, value = receiver.recv()
        except EOFError:
            raise OutboundError("remote_unavailable", True) from None
        if not okay:
            raise OutboundError(*value)
        return value
    finally:
        sender.close()
        receiver.close()
        if process.pid:
            process.join(timeout=0.1)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
            process.close()


def _post_json(url, payload, *, headers=None, timeout=15, max_response=1048576,
               allow_local_test=False):
    if not 0 < timeout <= 120 or not 1 <= max_response <= 4194304:
        raise OutboundError("invalid_transport_limits")
    encoded = json.dumps(payload, allow_nan=False, separators=(",", ":")).encode()
    if len(encoded) > 1048576:
        raise OutboundError("request_too_large")
    parsed, addresses = destination(url, allow_local_test)
    # Resolve once, validate every answer, then connect to the selected numeric address.
    family, kind, protocol, _, address = addresses[0]
    started = time.monotonic()
    connection = PinnedConnection(parsed.hostname, parsed.port, timeout=timeout)
    sock = socket.socket(family, kind, protocol)
    sock.settimeout(timeout)
    try:
        sock.connect(address)
        if parsed.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=parsed.hostname)
        connection.sock = sock
        path = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
        outgoing = {"Content-Type": "application/json", "Accept": "application/json",
                    "Accept-Encoding": "identity", **(headers or {})}
        if any("\r" in str(v) or "\n" in str(v) for v in outgoing.values()):
            raise OutboundError("invalid_headers")
        connection.request("POST", path, body=encoded, headers=outgoing)
        response = connection.getresponse()
        if 300 <= response.status < 400:
            raise OutboundError("redirect_rejected")
        if response.status < 200 or response.status >= 300:
            raise OutboundError("remote_http_error", response.status == 429 or response.status >= 500)
        if response.getheader("Content-Encoding", "identity") != "identity":
            raise OutboundError("encoded_response_rejected")
        chunks, size = [], 0
        while True:
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                raise OutboundError("remote_timeout", True)
            sock.settimeout(remaining)
            chunk = response.read1(min(65536, max_response + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size > max_response:
                raise OutboundError("response_too_large")
        if not chunks:
            return {}
        value = json.loads(b"".join(chunks))
        if not isinstance(value, dict):
            raise OutboundError("invalid_remote_response")
        return value
    except OutboundError:
        raise
    except (TimeoutError, socket.timeout):
        raise OutboundError("remote_timeout", True) from None
    except (OSError, http.client.HTTPException):
        raise OutboundError("remote_unavailable", True) from None
    except (ValueError, UnicodeError):
        raise OutboundError("invalid_remote_response") from None
    finally:
        connection.close()
        sock.close()
