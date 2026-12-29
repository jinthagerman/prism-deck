"""Worlds on doodcraft, the family's own server. The API is described in doodcraft's docs/deck-api.md."""
import contextlib
import hashlib
import http.client
import json
import os
import re
import select
import shutil
import socket
import tarfile
import threading
import time
import urllib.parse

from . import UserError, prism, worlds
from .http import _context

POLL_SECONDS = 4
EXPORT_SECONDS = 30 * 60
UNREACHABLE = "Could not reach doodcraft. This only works on the home network."


class SignedOut(UserError):
    pass


class NotFound(UserError):
    pass


def clean_url(text):
    text = text.strip()
    parts = urllib.parse.urlsplit(text if "://" in text else "http://" + text)
    try:
        port = parts.port
    except ValueError:
        port = 0
    host = parts.hostname or ""
    if (parts.scheme not in ("http", "https") or not re.fullmatch(r"[A-Za-z0-9.-]+", host) or port == 0
            or parts.path not in ("", "/") or parts.query or parts.fragment or "@" in parts.netloc):
        raise UserError("That does not look like doodcraft's address. Example: 192.168.1.10:8080")
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


class Client:
    """Talks to one doodcraft. Never follows redirects, so the token only goes to the address that was entered."""

    def __init__(self, url, token=None):
        self.url, self.token = url, token

    @contextlib.contextmanager
    def _connect(self, timeout):
        parts = urllib.parse.urlsplit(self.url)
        if parts.scheme == "https":
            conn = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=5, context=_context())
        else:
            conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=5)
        try:
            conn.connect()
            conn.sock.settimeout(timeout)
            yield conn
        except (OSError, http.client.HTTPException) as e:
            raise UserError(UNREACHABLE) from e
        finally:
            conn.close()

    def _headers(self):
        return {"User-Agent": "prism-deck", **({"Authorization": f"Bearer {self.token}"} if self.token else {})}

    def _check(self, reply):
        if reply.status == 200:
            return
        try:
            text = str(json.loads(reply.read(100_000))["error"])[:300]
        except (ValueError, KeyError, TypeError):
            text = f"doodcraft returned an error ({reply.status})."
        raise {401: SignedOut, 404: NotFound}.get(reply.status, UserError)(text)

    def _json(self, reply):
        self._check(reply)
        try:
            return json.loads(reply.read(4 << 20))
        except ValueError as e:
            raise UserError("That address did not answer like doodcraft does.") from e

    def call(self, method, path, body=None):
        data = None if method == "GET" else json.dumps(body or {}).encode()
        headers = self._headers()
        if data is not None:
            headers["Content-Type"] = "application/json"
        with self._connect(60) as conn:
            conn.request(method, "/api/deck" + path, data, headers)
            return self._json(conn.getresponse())

    def upload(self, path, write_to):
        """PUT whatever write_to(file) writes, without storing it first."""
        with self._connect(10 * 60) as conn:
            conn.putrequest("PUT", "/api/deck" + path)
            for name, value in {**self._headers(), "Content-Type": "application/gzip", "Transfer-Encoding": "chunked"}.items():
                conn.putheader(name, value)
            conn.endheaders()
            try:
                write_to(_Chunks(conn))
                conn.send(b"0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass  # it may have refused early, and said why
            return self._json(conn.getresponse())

    def download(self, path, dest, sha512, progress):
        digest, done = hashlib.sha512(), 0
        with self._connect(120) as conn:
            conn.request("GET", "/api/deck" + path, headers=self._headers())
            reply = conn.getresponse()
            self._check(reply)
            with open(dest, "wb") as f:
                while chunk := reply.read(1 << 20):
                    digest.update(chunk)
                    f.write(chunk)
                    done += len(chunk)
                    progress(done)
        if digest.hexdigest() != sha512:
            raise UserError("The world was damaged on the way. Try again.")


class _Chunks:
    def __init__(self, conn):
        self.conn = conn

    def write(self, data):
        if data:
            if select.select([self.conn.sock], [], [], 0)[0]:
                raise BrokenPipeError  # an answer before the end means it was refused, so don't send the rest
            self.conn.send(b"%x\r\n" % len(data) + bytes(data) + b"\r\n")
        return len(data)


class Cloud:
    def __init__(self, core):
        self.core = core
        self.busy = threading.Lock()  # one world on its way at a time
        self.sending = None
        self.planned = set()  # shown to someone who has not decided yet

    # ---- signing in, one person per Steam account ----

    def _saved(self, steam_id):
        return self.core._settings().get("doodcraft", {}).get(str(steam_id))

    def _change(self, edit):
        with self.core.lock:
            s = self.core._settings()
            edit(s)
            self.core._save(s)

    def status(self, steam_id):
        saved = self._saved(steam_id)
        return saved and {"url": saved["url"], "name": saved["user"]["name"], "role": saved["user"]["role"]}

    def find(self, address):
        url = clean_url(address)
        try:
            found = Client(url).call("GET", "")
        except NotFound:
            found = {}
        if not isinstance(found, dict) or not found.get("doodcraft"):
            raise UserError("There is no doodcraft at that address, or it is too old.")
        if found.get("api") != 1:
            raise UserError("This doodcraft is newer than Prism Deck. Update the plugin.")
        return {"url": url, "people": found["people"]}

    def pair(self, steam_id, url, user, pin):
        made = Client(clean_url(url)).call("POST", "/pair", {"user": user, "pin": pin, "device": socket.gethostname()[:40]})
        saved = {"url": clean_url(url), "token": made["token"], "user": made["user"]}
        self._change(lambda s: s.setdefault("doodcraft", {}).__setitem__(str(steam_id), saved))
        return self.status(steam_id)

    def unpair(self, steam_id):
        with contextlib.suppress(UserError):  # sign out here even if it cannot be reached
            self._call(steam_id, "POST", "/unpair")
        self._forget(steam_id)

    def _forget(self, steam_id):
        self._change(lambda s: s.get("doodcraft", {}).pop(str(steam_id), None))

    def _client(self, steam_id):
        saved = self._saved(steam_id)
        if not saved:
            raise UserError("Connect to doodcraft first.")
        return Client(saved["url"], saved["token"])

    @contextlib.contextmanager
    def _signed_in(self, steam_id):
        try:
            yield self._client(steam_id)
        except SignedOut as e:
            self._forget(steam_id)
            raise UserError("Doodcraft signed this Deck out. Connect again.") from e

    def _call(self, steam_id, method, path, body=None):
        with self._signed_in(steam_id) as client:
            return client.call(method, path, body)

    def me(self, steam_id):
        return self._call(steam_id, "GET", "/me")

    def set_account(self, steam_id, name):
        return self._call(steam_id, "POST", "/account", {"name": name.strip()})

    def _account(self, steam_id):
        account = self.me(steam_id).get("account")
        if not account:
            raise UserError("Add your Minecraft account on the doodcraft page first. You can't join worlds without it.")
        return account["uuid"]

    # ---- worlds ----

    def list_worlds(self, steam_id):
        found = self._call(steam_id, "GET", "/worlds")
        here = {i["server"].lower(): i for i in self.core.list_instances() if i["server"]}
        for w in found["worlds"]:
            i = here.get((w.get("address") or "").lower())
            w["instance"] = i and i["id"]
            w["fits"] = not i or w.get("minecraft") in (None, i["minecraft"])
        return found

    def power(self, steam_id, world, action):
        if action not in ("start", "stop", "restart"):
            raise UserError("Unknown action.")
        return self._call(steam_id, "POST", f"/worlds/{int(world)}/{action}")

    def wake(self, steam_id, iid):
        """Give the world an instance joins a head start. Joining wakes it too, so failing does not matter.
        Says whether the world is on its way to another game host, as nobody can join until it gets there."""
        address = next((i["server"].lower() for i in self.core.list_instances() if i["id"] == iid), "")
        if not address or not self._saved(steam_id):
            return {"moving": False}
        with contextlib.suppress(UserError):
            for w in self._call(steam_id, "GET", "/worlds")["worlds"]:
                if (w.get("address") or "").lower() == address:
                    if w["status"] == "asleep":
                        w = self.power(steam_id, w["id"], "start")
                    return {"moving": w["status"] == "moving"}
        return {"moving": False}

    def get_instance(self, steam_id, world):
        """Make an instance that joins this world."""
        w = self._call(steam_id, "GET", f"/worlds/{int(world)}")
        if not w.get("address"):
            raise UserError("This world has no address yet. Try again in a minute.")
        spec = self._call(steam_id, "GET", f"/worlds/{int(world)}/instance")
        return self.core.make_for_world(w["name"], spec, w["address"])

    # ---- moving a world there ----

    def plan(self, steam_id, iid, folder, name, players=()):
        path, info = self.core._open(iid)
        if info["loader"] not in ("Fabric", "NeoForge", None):
            raise UserError(f"Doodcraft can't run {info['loader']} worlds.")
        if prism.is_running(path):
            raise UserError("Close the game first.")
        game = prism.game_dir(path)
        world = worlds.world_dir(game, folder)
        account = self._account(steam_id)
        body = {"name": name.strip(), "minecraft": info["minecraft"], "loader": None, "players": list(players)}
        size = worlds.size(world)
        if info["loader"]:
            _, rows = self.core._installed(path)
            uid = prism.FABRIC if info["loader"] == "Fabric" else "net.neoforged"
            body.update(loader=info["loader"].lower(), loaderVersion=prism.component_versions(path).get(uid),
                        mods=[{"file": r["file"], "hash": r["sha1"]} for r in rows if r["enabled"]])
            size += worlds.size(os.path.join(game, "config"))
        plan = self._call(steam_id, "POST", "/imports", {**body, "worldBytes": size})
        move = {"steam": str(steam_id), "instance": iid, "folder": folder, "name": plan["name"], "bytes": size}
        self.planned.add(plan["id"])
        self._change(lambda s: s.setdefault("moves", {}).__setitem__(plan["id"], move))
        owner = worlds.describe(world)["owner"]
        others = [w["name"] for w in worlds.list_worlds(game) if w["folder"] != folder]
        return {**plan, "other_owner": bool(owner) and owner != account, "other_worlds": others}

    def cancel(self, steam_id, move):
        with contextlib.suppress(UserError):
            self._call(steam_id, "POST", f"/imports/{urllib.parse.quote(move, safe='')}/cancel")
        self._drop(move)

    def _drop(self, move):
        self.planned.discard(move)
        self._change(lambda s: s.get("moves", {}).pop(move, None))

    def send(self, steam_id, move):
        m = self.core._settings().get("moves", {}).get(move)
        if not m or m["steam"] != str(steam_id):
            raise UserError("That move is no longer waiting. Start again.")
        if not self.busy.acquire(blocking=False):
            raise UserError("Another world is still on its way.")
        self.sending = move
        try:
            path, info = self.core._open(m["instance"])
            game = prism.game_dir(path)
            folders = {"world": worlds.world_dir(game, m["folder"])}
            config = os.path.join(game, "config")
            if info["loader"] and os.path.isdir(config):
                folders["config"] = config

            def write(out):
                self._closed(path)
                last, sent = time.monotonic(), 0

                def moved(size):
                    nonlocal last, sent
                    sent += size
                    if time.monotonic() - last > 1:
                        last = time.monotonic()
                        self._closed(path)
                        self.core.progress(f"Sending {min(99, sent * 100 // max(1, m['bytes']))}%")

                worlds.pack(folders, out, moved)
                self._closed(path)
                self.core.progress("Doodcraft is checking the world")

            with self._signed_in(steam_id) as client:
                return client.upload(f"/imports/{urllib.parse.quote(move, safe='')}/world", write)
        except tarfile.TarError as e:
            raise UserError("The world changed while it was being sent. Try again.") from e
        finally:
            self.sending = None
            self.busy.release()

    @staticmethod
    def _closed(path):
        if prism.is_running(path):
            raise UserError("The game was started, so sending stopped. Close it and try again.")

    def moves(self, steam_id):
        """Where each move of this account is. Finishes the ones that worked."""
        out = []
        for move, m in list(self.core._settings().get("moves", {}).items()):
            if m["steam"] != str(steam_id) or not self._saved(steam_id):
                continue
            if move == self.sending:
                out.append({"id": move, "name": m["name"], "state": "sending", "world": None})
                continue
            try:
                now = self._call(steam_id, "GET", f"/imports/{urllib.parse.quote(move, safe='')}")
            except NotFound:
                self._drop(move)
                continue
            state = now["state"]
            if state == "upload":  # never sent. If the plugin restarted meanwhile, nobody is going to.
                if move not in self.planned:
                    self.cancel(steam_id, move)
                continue
            if state == "done" and not self._finish(steam_id, m, now["world"]):
                state = "starting"
            if state in ("done", "failed"):
                self._drop(move)
            out.append({"id": move, "name": m["name"], "state": state, "world": now.get("world")})
        return out

    def _finish(self, steam_id, m, world):
        """Point the instance at the server, and mark the old copy. False if that has to wait."""
        address = self._call(steam_id, "GET", f"/worlds/{int(world)}").get("address")
        if not address:
            return False
        with self.core.lock:
            try:
                path, _ = self.core._open(m["instance"])
                old = worlds.world_dir(prism.game_dir(path), m["folder"])
            except UserError:
                return True  # deleted here meanwhile, so there is nothing to mark
            if prism.is_running(path):
                return False
            prism.join_server(path, m["name"], address)
            worlds.mark_moved(old)
        return True

    # ---- bringing one back ----

    def bring_back(self, steam_id, world):
        """Copy a world into a new instance of its own. Returns that instance."""
        world = int(world)
        if not self.busy.acquire(blocking=False):
            raise UserError("Another world is still on its way.")
        base = prism.instances_dir(self.core.home)
        file = os.path.join(base, ".decky-download")
        try:
            owner = self._account(steam_id)
            w = next((w for w in self.list_worlds(steam_id)["worlds"] if w["id"] == world), None)
            if not w:
                raise UserError("That world no longer exists.")
            spec = self._call(steam_id, "GET", f"/worlds/{world}/instance")
            self.core.progress("Doodcraft is packing the world")
            export = self._call(steam_id, "POST", f"/worlds/{world}/exports")
            until = time.monotonic() + EXPORT_SECONDS
            while export["state"] not in ("ready", "failed"):
                if time.monotonic() > until:
                    raise UserError("Packing the world took too long. Try again later.")
                time.sleep(POLL_SECONDS)
                export = self._call(steam_id, "GET", f"/exports/{urllib.parse.quote(export['id'], safe='')}")
            if export["state"] == "failed":
                raise UserError(export.get("error") or "Doodcraft could not pack the world.")
            size = export["bytes"]
            if shutil.disk_usage(base).free < size * 2 + (1 << 30):
                raise UserError("There is not enough free space for this world.")
            with self._signed_in(steam_id) as client:
                client.download(f"/exports/{urllib.parse.quote(export['id'], safe='')}/file", file, export["sha512"],
                                lambda done: self.core.progress(f"Downloading {done * 100 // max(1, size)}%"))

            def put(game):
                self.core.progress("Unpacking the world")
                worlds.put_back(file, os.path.join(game, "saves"), w["name"], owner)

            source = w["instance"] if w["fits"] else None
            return self.core.make_for_world(f"{w['name']} (on this Deck)", spec, "", source, put)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(file)
            self.busy.release()
