"""Minecraft's NBT format, read and written without changing anything that is not understood.

A tag is (type, value). Compounds are {name: tag}, lists are (item type, [values]). Names, strings, numbers and arrays
stay raw bytes, so whatever was read is written back exactly.
"""
import gzip
import io
import os
import struct

from . import UserError

END, STRING, LIST, COMPOUND, INT_ARRAY = 0, 8, 9, 10, 11
_FIXED = {1: 1, 2: 2, 3: 4, 4: 8, 5: 4, 6: 8}
_ARRAYS = {7: 1, INT_ARRAY: 4, 12: 8}
_MAX_BYTES = 64 << 20


class _Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, n):
        if n < 0 or self.at + n > len(self.data):
            raise ValueError("NBT data ends too early")
        self.at += n
        return self.data[self.at - n : self.at]

    def number(self, fmt):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def string(self):
        return self.take(self.number(">H"))

    def value(self, kind):
        if kind in _FIXED:
            return self.take(_FIXED[kind])
        if kind in _ARRAYS:
            return self.take(self.number(">i") * _ARRAYS[kind])
        if kind == STRING:
            return self.string()
        if kind == LIST:
            item, count = self.number(">b"), self.number(">i")
            if item == END and count > 0:
                raise ValueError("Bad NBT list")
            return item, [self.value(item) for _ in range(count)]
        if kind == COMPOUND:
            out = {}
            while (child := self.number(">b")) != END:
                name = self.string()
                out[name] = (child, self.value(child))
            return out
        raise ValueError("Unknown NBT tag")


def _write(kind, value):
    if kind in _FIXED:
        return value
    if kind in _ARRAYS:
        return struct.pack(">i", len(value) // _ARRAYS[kind]) + value
    if kind == STRING:
        return struct.pack(">H", len(value)) + value
    if kind == LIST:
        item, values = value
        return struct.pack(">bi", item, len(values)) + b"".join(_write(item, v) for v in values)
    return b"".join(struct.pack(">b", k) + _write(STRING, n) + _write(k, v) for n, (k, v) in value.items()) + b"\0"


def encode(text):
    """Java's variant of UTF-8, which writes emoji as two halves."""
    halves = text.encode("utf-16-be", "surrogatepass")
    units = (chr(int.from_bytes(halves[i : i + 2], "big")) for i in range(0, len(halves), 2))
    return "".join(units).encode("utf-8", "surrogatepass").replace(b"\0", b"\xc0\x80")


def decode(raw):
    text = raw.replace(b"\xc0\x80", b"\0").decode("utf-8", "surrogatepass" if b"\xed" in raw else "replace")
    return text.encode("utf-16-be", "surrogatepass").decode("utf-16-be", "replace")


def loads(data):
    """The root compound of a gzipped file."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            raw = f.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError("NBT data is too large")
        r = _Reader(raw)
        if r.number(">b") != COMPOUND:
            raise ValueError("Not an NBT compound")
        r.string()
        return r.value(COMPOUND)
    except (OSError, EOFError, ValueError, struct.error, RecursionError) as e:
        raise UserError("A file in this world is damaged.") from e


def dumps(root):
    return gzip.compress(b"\x0a\0\0" + _write(COMPOUND, root))


def load(path):
    try:
        with open(path, "rb") as f:
            return loads(f.read())
    except FileNotFoundError as e:
        raise UserError("This world has no level.dat.") from e


def save(path, root):
    tmp = path + ".decky-tmp"
    with open(tmp, "wb") as f:
        f.write(dumps(root))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
