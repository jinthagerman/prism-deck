"""Small HTTP helper. Standard library only: Decky ships its own Python."""
import hashlib
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from . import UserError

USER_AGENT = "prism-deck"
_CA_FILES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem")
_cache: dict = {}
_CACHE_SECONDS = 300


def _context() -> ssl.SSLContext:
    # Decky's bundled Python does not always know where the system CAs are.
    for path in _CA_FILES:
        if os.path.exists(path):
            return ssl.create_default_context(cafile=path)
    return ssl.create_default_context()


def _open(url, data=None):
    headers = {"User-Agent": USER_AGENT}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    host = urllib.parse.urlsplit(url).hostname
    try:
        return urllib.request.urlopen(req, timeout=30, context=_context())
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise UserError("Too many requests. Wait a minute and try again.") from e
        raise UserError(f"{host} returned an error ({e.code}).") from e
    except OSError as e:
        raise UserError(f"Could not reach {host}. Is the Deck online?") from e


def get_json(url, params=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    hit = _cache.get(url)
    if hit and time.monotonic() - hit[0] < _CACHE_SECONDS:
        return hit[1]
    with _open(url) as r:
        value = json.load(r)
    if len(_cache) > 200:
        _cache.clear()
    _cache[url] = (time.monotonic(), value)
    return value


def post_json(url, body):
    with _open(url, json.dumps(body).encode()) as r:
        return json.load(r)


def download(url, dest, sha512, hosts=("cdn.modrinth.com",)):
    """Download to dest, and keep it only if the checksum matches."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in hosts:
        raise UserError("Refused to download a mod from an unknown place.")
    digest = hashlib.sha512()
    try:
        with _open(url) as r, open(dest, "wb") as f:
            while chunk := r.read(1 << 18):
                digest.update(chunk)
                f.write(chunk)
    except OSError as e:
        raise UserError("A download was interrupted. Try again.") from e
    if digest.hexdigest() != sha512:
        os.unlink(dest)
        raise UserError("A downloaded mod was damaged. Try again.")
