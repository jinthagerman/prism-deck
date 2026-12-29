"""Moving worlds and installing packs. Needs internet for the pack and mod tests."""
import hashlib
import io
import json
import os
import tarfile
import threading
import unittest
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from test_backend import Base
from prism_deck import UserError, cloud, modrinth, nbt, packs, prism, worlds

ME, FRIEND = str(uuid.UUID(int=0xA1 << 120)), str(uuid.UUID(int=0xB2 << 120))
I, S, C = nbt.INT_ARRAY, nbt.STRING, nbt.COMPOUND


def player(who, xp):
    return {b"UUID": (I, uuid.UUID(who).bytes), b"XpLevel": (3, xp.to_bytes(4, "big")),
            b"Pos": (nbt.LIST, (6, [bytes(8)] * 3)), b"Empty": (nbt.LIST, (0, []))}


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def get(path):
    with open(path, "rb") as f:
        return f.read()


def make_world(root, new):
    data = {b"LevelName": (S, "Zoë's castle".encode()), b"Version": (C, {b"Name": (S, b"26.2" if new else b"1.21.1")})}
    folder = "players/data" if new else "playerdata"
    if new:
        data[b"singleplayer_uuid"] = (I, uuid.UUID(ME).bytes)
    else:
        data[b"Player"] = (C, player(ME, 7))
    put(f"{root}/level.dat", nbt.dumps({b"Data": (C, data)}))
    put(f"{root}/{folder}/{ME}.dat", nbt.dumps(player(ME, 7 if new else 1)))
    put(f"{root}/{folder}/{FRIEND}.dat", nbt.dumps(player(FRIEND, 3)))
    put(f"{root}/region/r.0.0.mca", os.urandom(5000))
    put(f"{root}/session.lock", b"x")
    return folder


class Worlds(Base):
    def setUp(self):
        super().setUp()
        self.game = os.path.join(self.home, "game")

    def level(self, path):
        return worlds._data(nbt.load(os.path.join(path, "level.dat")))

    def test_round_trip(self):
        for new in (False, True):
            with self.subTest(new=new):
                root = os.path.join(self.game, f"saves/World{new}")
                folder = make_world(root, new)
                os.link(f"{root}/region/r.0.0.mca", f"{root}/region/twin.mca")
                os.symlink("/etc/hosts", f"{root}/link")
                before = {n: get(f) for f, n in worlds._files(root)}
                info = worlds.describe(root)
                self.assertEqual((info["name"], info["minecraft"], info["owner"], info["players"]),
                                 ("Zoë's castle", "26.2" if new else "1.21.1", ME, sorted([ME, FRIEND])))
                archive, saves, sent = os.path.join(self.home, f"{new}.tgz"), os.path.join(self.home, f"back{new}"), []
                with open(archive, "wb") as f:
                    worlds.pack({"world": root, "config": self.instances}, f, sent.append)
                self.assertEqual(sum(sent), info["bytes"])
                worlds.unpack(archive, saves + "-plain")
                self.assertEqual({n: get(f) for f, n in worlds._files(saves + "-plain")}, before)
                # They played on the server, then the world comes back.
                put(f"{root}/{folder}/{ME}.dat", nbt.dumps(player(ME, 42)))
                with open(archive, "wb") as f:
                    worlds.pack({"world": root}, f, sent.append)
                names = [worlds.put_back(archive, saves, "My: World 🐉", ME) for _ in range(2)]
                self.assertEqual(names, ["My_ World", "My_ World (2)"])
                self.assertEqual(sorted(os.listdir(saves)), names)
                back = os.path.join(saves, names[0])
                level = self.level(back)
                self.assertEqual(worlds.describe(back)["name"], "My: World 🐉")
                if new:
                    self.assertNotIn(b"Player", level)
                    self.assertEqual(worlds._owner(level), ME)
                else:
                    self.assertEqual(level[b"Player"], (C, player(ME, 42)))
                worlds.mark_moved(root)
                worlds.mark_moved(root)
                self.assertEqual(worlds.describe(root)["name"], "Zoë's castle (moved)")

    def test_bad_archives(self):
        def archive(*entries):
            path = os.path.join(self.home, "bad.tgz")
            with tarfile.open(path, "w:gz") as t:
                for name, kind in entries:
                    info = tarfile.TarInfo(name)
                    info.type, info.linkname = kind, "/etc/passwd"
                    t.addfile(info, io.BytesIO())
            return path

        R = tarfile.REGTYPE
        for n, bad in enumerate(([("../x", R)], [("/x", R)], [("world/../../x", R)], [("world/level.dat", tarfile.SYMTYPE)],
                                 [("world/level.dat", tarfile.LNKTYPE)], [("level.dat", R)],
                                 [("world/level.dat", R), ("world/level.dat", R)])):
            with self.assertRaises(UserError, msg=bad):
                worlds.unpack(archive(*bad), os.path.join(self.home, f"out{n}"))
        self.assertFalse(os.path.exists(os.path.join(self.home, "x")))
        put(os.path.join(self.home, "cut.tgz"), b"\x1f\x8b nonsense")
        with self.assertRaises(UserError):
            worlds.unpack(os.path.join(self.home, "cut.tgz"), os.path.join(self.home, "cut"))
        for bad in ("..", "", "a/b"):
            with self.assertRaises(UserError):
                worlds.world_dir(self.game, bad)
        with self.assertRaises(UserError):
            nbt.loads(b"junk")


class Packs(Base):
    def test_small_pack(self):
        jar = modrinth.main_file(modrinth.best_version("1eAoo2KR", "1.21.1", "neoforge"))

        def build(files=(), extra=()):
            index = {"formatVersion": 1, "game": "minecraft", "files": list(files),
                     "dependencies": {"minecraft": "1.21.1", "neoforge": "21.1.264"}}
            out = os.path.join(self.home, "p.mrpack")
            with zipfile.ZipFile(out, "w") as z:
                z.writestr("modrinth.index.json", json.dumps(index))
                for name, text in extra:
                    z.writestr(name, text)
            return out

        real = packs.download

        def fake(url, dest, sha512, hosts):
            if url != "pack":
                return real(url, dest, sha512, hosts)
            with open(source, "rb") as a, open(dest, "wb") as b:
                b.write(a.read())

        entry = {"path": "mods/yacl.jar", "downloads": [jar["url"]], "hashes": jar["hashes"]}
        server_only = {**entry, "path": "mods/server.jar", "env": {"client": "unsupported", "server": "required"}}
        with mock.patch.object(packs, "download", fake):
            source = build([entry, server_only], [("overrides/config/a.txt", "a"), ("client-overrides/config/a.txt", "b")])
            made = self.core.make_for_world("Cobble", {"pack": {"url": "pack", "sha512": "x"}}, "cobble.mc.home")
            info = self.core.list_instances()[0]
            self.assertEqual((info["minecraft"], info["loader"], info["server"]), ("1.21.1", "NeoForge", "cobble.mc.home"))
            game = os.path.join(self.instances, made["id"], "minecraft")
            self.assertEqual(get(f"{game}/config/a.txt"), b"b")
            mods = os.listdir(f"{game}/mods")
            self.assertEqual((len(mods), "yacl.jar" in mods), (2, True), mods)
            self.assertTrue(any("controlify" in m for m in mods))
            self.assertEqual(made["skipped"], [])
            for bad in ([{**entry, "path": "../../x.jar"}], [{**entry, "path": "/x.jar"}],
                        [{**entry, "downloads": ["https://example.com/a.jar"]}]):
                source = build(bad)
                with self.assertRaises(UserError):
                    self.core.make_for_world("Bad", {"pack": {"url": "pack", "sha512": "x"}})
            source = build([], [("overrides/../../x", "a")])
            with self.assertRaises(UserError):
                self.core.make_for_world("Bad", {"pack": {"url": "pack", "sha512": "x"}})
        self.assertEqual(os.listdir(self.instances), [made["id"]])


class Doodcraft(BaseHTTPRequestHandler):
    """A stand-in that follows docs/deck-api.md."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def answer(self, value, status=200):
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def handle_any(self):
        s = self.server
        path = self.path.removeprefix("/api/deck")
        route = f"{self.command} {path}"
        body = None
        if self.command == "POST":
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if route == "GET ":
            return self.answer({"doodcraft": True, "api": 1, "people": [{"id": 1, "name": "Alex"}], "canImport": True})
        if route == "POST /pair":
            if body["pin"] != "1234":
                return self.answer({"error": "That PIN isn't right."}, 401)
            return self.answer({"token": "secret", "user": {"id": 1, "name": "Alex", "role": "kid"}})
        if self.headers["Authorization"] != "Bearer secret" or s.signed_out:
            return self.answer({"error": "Pair again."}, 401)
        if route == "GET /me":
            return self.answer({"id": 1, "account": {"uuid": ME, "name": "AlexMC"}, "friends": []})
        world = {"id": 7, "name": "Castle", "status": s.world_status, "address": "castle.mc.home", "minecraft": "26.2", "actions": ["start"]}
        if route == "GET /worlds":
            return self.answer({"reachable": True, "worlds": [world]})
        if route in ("GET /worlds/7", "POST /worlds/7/start"):
            if self.command == "POST":
                s.started += 1
                world["status"] = s.start_gives
            return self.answer(world)
        if route == "GET /worlds/7/instance":
            return self.answer({"minecraft": "26.2", "loader": None, "loaderVersion": None, "pack": None, "mods": []})
        if route == "POST /imports":
            s.plan = body
            s.state = "upload"
        elif route == "PUT /imports/a/world":
            if s.refuse:
                self.answer({"error": "That world is too big."}, 413)
                self.close_connection = True
                return
            data = b""
            while size := int(self.rfile.readline() or b"-1", 16):
                if size < 0:
                    self.close_connection = True
                    return  # broken off: nothing was made
                data += self.rfile.read(size)
                self.rfile.readline()
            self.rfile.readline()
            s.uploaded, s.state = data, "building"
        elif route == "POST /imports/a/cancel":
            s.state = "cancelled"
        elif route == "POST /worlds/7/exports":
            return self.answer({"id": "e", "state": "packing", "bytes": None, "sha512": None, "error": None})
        elif route == "GET /exports/e":
            return self.answer({"id": "e", "state": "ready", "bytes": len(s.uploaded), "error": None, "sha512": s.sha or hashlib.sha512(s.uploaded).hexdigest()})
        elif route == "GET /exports/e/file":
            return self.answer(s.uploaded)
        elif route != "GET /imports/a":
            return self.answer({"error": "Not found."}, 404)
        self.answer({"id": "a", "state": s.state, "name": "Castle", "world": 7, "mods": {}, "players": {}})

    do_GET = do_POST = do_PUT = handle_any


class Moving(Base):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Doodcraft)
        self.server.__dict__.update(signed_out=False, world_status="asleep", start_gives="waking", started=0, refuse=False, sha=None, state="", uploaded=b"")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.address = f"127.0.0.1:{self.server.server_port}"
        self.cloud = self.core.cloud

    def test_there_and_back(self):
        c = self.cloud
        found = c.find(self.address)
        with self.assertRaisesRegex(UserError, "PIN isn't right"):
            c.pair("9", found["url"], 1, "0000")
        self.assertIsNone(c.status("9"))
        self.assertEqual(c.pair("9", found["url"], 1, "1234")["name"], "Alex")
        self.assertEqual(os.stat(self.core.settings_path).st_mode & 0o777, 0o600)
        self.assertIsNone(c.status("8"))

        iid = self.core.create("Castle", "26.2")["id"]
        path = os.path.join(self.instances, iid)
        root = f"{path}/minecraft/saves/Castle"
        make_world(root, True)
        put(f"{path}/minecraft/config/a.txt", b"setting")
        lithium = next(m["file"] for m in self.core.list_mods(iid) if m["title"] == "Lithium")
        self.core.toggle_mod(iid, lithium, False)

        plan = c.plan("9", iid, "Castle", "Castle")
        sent = self.server.plan
        self.assertEqual((sent["minecraft"], sent["loader"], plan["other_owner"], plan["other_worlds"]), ("26.2", "fabric", False, []))
        self.assertNotIn(lithium, [m["file"] for m in sent["mods"]])
        self.assertGreater(sent["worldBytes"], 5000)
        self.assertEqual(c.moves("9"), [])  # waiting for a decision, and kept
        self.server.refuse = True
        with self.assertRaisesRegex(UserError, "too big"):
            c.send("9", plan["id"])
        self.server.refuse = False
        with mock.patch.object(prism, "is_running", side_effect=[False, True]):
            with self.assertRaisesRegex(UserError, "game was started"):
                c.send("9", plan["id"])
        self.assertEqual(self.server.uploaded, b"")
        before = {n: get(f) for f, n in worlds._files(root)}
        c.send("9", plan["id"])
        with tarfile.open(fileobj=io.BytesIO(self.server.uploaded)) as t:
            names = t.getnames()
            self.assertLessEqual({"world/level.dat", "config/a.txt"}, set(names))
            # Promised in deck-api.md: doodcraft has to know the owner before it sees the player files.
            self.assertLess(names.index("world/level.dat"), min(i for i, n in enumerate(names) if n.startswith("world/players/")))
        self.assertEqual(c.moves("9")[0]["state"], "building")
        self.assertEqual({n: get(f) for f, n in worlds._files(root)}, before)
        self.server.state = "done"
        with mock.patch.object(prism, "is_running", return_value=True):
            self.assertEqual(c.moves("9")[0]["state"], "starting")
        self.assertEqual(c.moves("9")[0]["state"], "done")
        self.assertEqual(c.moves("9"), [])
        self.assertEqual(self.core.list_instances()[0]["server"], "castle.mc.home")
        self.assertEqual(worlds.describe(root)["name"], "Zoë's castle (moved)")
        world = c.list_worlds("9")["worlds"][0]
        self.assertEqual((world["instance"], world["fits"]), (iid, True))
        self.assertEqual(c.wake("9", iid), {"moving": False})
        self.assertEqual(self.server.started, 1)
        self.server.start_gives = "moving"
        self.assertEqual(c.wake("9", iid), {"moving": True})
        self.server.world_status = "moving"
        self.assertEqual(c.wake("9", iid), {"moving": True})
        self.assertEqual(self.server.started, 2)
        self.server.world_status = "asleep"

        with mock.patch.object(cloud, "POLL_SECONDS", 0):
            self.server.sha = "0" * 128
            with self.assertRaisesRegex(UserError, "damaged"):
                c.bring_back("9", 7)
            self.server.sha = None
            self.assertEqual(os.listdir(self.instances), [iid])
            made = c.bring_back("9", 7)
        info = next(i for i in self.core.list_instances() if i["id"] == made["id"])
        self.assertEqual((info["name"], info["server"], info["minecraft"]), ("Castle (on this Deck)", "", "26.2"))
        self.assertEqual(self.mods(made["id"]), self.mods(iid))
        self.assertEqual([w["name"] for w in self.core.list_worlds(made["id"])], ["Castle"])
        self.assertEqual(len(self.core.list_worlds(iid)), 1)

        self.server.signed_out = True
        with self.assertRaisesRegex(UserError, "Connect again"):
            c.list_worlds("9")
        self.assertIsNone(c.status("9"))

    def test_a_forgotten_plan_is_cancelled(self):
        c = self.cloud
        c.pair("9", self.address, 1, "1234")
        self.core._save({**self.core._settings(), "moves": {"a": {"steam": "9", "name": "x"}}})
        self.server.state = "upload"
        self.assertEqual(c.moves("9"), [])
        self.assertEqual(self.server.state, "cancelled")
        self.assertEqual(self.core._settings()["moves"], {})

    def test_get_instance(self):
        self.cloud.pair("9", self.address, 1, "1234")
        made = self.cloud.get_instance("9", 7)
        info = self.core.list_instances()[0]
        self.assertEqual((info["name"], info["server"], info["loader"]), ("Castle", "castle.mc.home", "Fabric"))
        self.assertIn("Controlify", " ".join(m["title"] for m in self.core.list_mods(made["id"])))

    def test_addresses(self):
        self.assertEqual(cloud.clean_url(" nas.local:8080/ "), "http://nas.local:8080")
        for bad in ("", "ftp://x", "http://a@b", "http://x/y", "x:99999", "x y"):
            with self.assertRaises(UserError, msg=bad):
                cloud.clean_url(bad)

    def test_settings_lines_are_kept(self):
        file = os.path.join(self.home, "instance.cfg")
        put(file, b"[General]\nname=A\nJoinServerOnLaunch=false\n[UI]\nx=1\n")
        prism.change_cfg(file, {"JoinServerOnLaunch": True})
        self.assertEqual(get(file), b"[General]\nJoinServerOnLaunch=true\nname=A\n[UI]\nx=1\n")


if __name__ == "__main__":
    unittest.main()
