"""Ask a Minecraft server which version it runs (Server List Ping)."""
import json
import re
import socket
import struct

from . import UserError

_ADDRESS = re.compile(r"^(?=.{1,253}(?::|$))([A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?)(?::(\d{1,5}))?$")


def parse_address(address):
    m = _ADDRESS.match(address.strip())
    port = int(m.group(2) or 25565) if m else 0
    if not 0 < port < 65536:
        raise UserError("That does not look like a server address.")
    return m.group(1), port


def _varint(n):
    n &= 0xFFFFFFFF
    out = b""
    while True:
        out += bytes([(n & 0x7F) | (0x80 if n > 0x7F else 0)])
        n >>= 7
        if not n:
            return out


def _read_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    return buf


def _read_varint(sock):
    value = 0
    for shift in range(0, 35, 7):
        b = _read_exact(sock, 1)[0]
        value |= (b & 0x7F) << shift
        if not b & 0x80:
            return value
    raise ValueError("bad varint")


def ping(address):
    host, port = parse_address(address)
    try:
        with socket.create_connection((host, port), timeout=6) as sock:
            sock.settimeout(6)
            raw = host.encode()
            handshake = b"\x00" + _varint(-1) + _varint(len(raw)) + raw + struct.pack(">H", port) + _varint(1)
            sock.sendall(_varint(len(handshake)) + handshake + b"\x01\x00")
            _read_varint(sock)
            if _read_varint(sock) != 0:
                raise ValueError("unexpected packet")
            size = _read_varint(sock)
            if size > 2_000_000:
                raise ValueError("reply too large")
            reply = json.loads(_read_exact(sock, size))
        return str(reply["version"]["name"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise UserError("Could not get an answer from that server.") from e


def match_version(name, releases):
    """The newest known release named in e.g. 'Paper 26.2' or 'Velocity 1.7.2-26.4'. releases: newest first."""
    named = set(re.findall(r"\d+(?:\.\d+)+", name))
    return next((r for r in releases if r in named), None)
