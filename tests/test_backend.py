"""End-to-end tests against the real Modrinth, Mojang and Prism services (needs internet).

Run: python3 -m unittest discover -s tests -v
"""
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py_modules"))
from prism_deck import UserError, content_filter, core, defaults, modrinth, prism, server_ping  # noqa: E402

OLD, NEW = "26.2", "26.3"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        root = os.path.join(self.home, ".var/app", prism.FLATPAK_ID, "data/PrismLauncher")
        self.instances = os.path.join(root, "instances")
        os.makedirs(self.instances)
        with open(os.path.join(root, "prismlauncher.cfg"), "w") as f:
            f.write("[General]\nInstanceDir=instances\n")
        self.core = core.Core(self.home, os.path.join(self.home, "settings"))

    def mods(self, iid):
        return sorted(f for f in os.listdir(os.path.join(self.instances, iid, "minecraft/mods")) if f[0] != ".")


class Instances(Base):
    def test_lifecycle(self):
        c = self.core
        made = c.create('Zoë\'s "World" = fun\\', OLD, "play.example.com:25570")
        iid = made["id"]
        self.assertRegex(iid, r"^[A-Za-z0-9-]+$")
        info = c.list_instances()[0]
        self.assertEqual(
            (info["name"], info["minecraft"], info["loader"], info["server"]),
            ('Zoë\'s "World" = fun\\', OLD, "Fabric", "play.example.com:25570"),
        )
        found = {m["project"] for m in c.list_mods(iid)}
        self.assertTrue({*core.REQUIRED, "P7dR8mSH"} <= found, found)

        with self.assertRaisesRegex(UserError, "already an instance"):
            c.create('Zoë\'s "World" = fun\\', OLD)

        controlify = next(m for m in c.list_mods(iid) if m["project"] == core.CONTROLIFY)
        api = next(m for m in c.list_mods(iid) if m["title"] == "Fabric API")
        c.toggle_mod(iid, controlify["file"], False)
        yacl = next(m for m in c.list_mods(iid) if m["project"] == "1eAoo2KR")
        c.toggle_mod(iid, yacl["file"], False)
        with self.assertRaisesRegex(UserError, "This mod needs YetAnotherConfigLib"):
            c.toggle_mod(iid, controlify["file"] + ".disabled", True)
        c.toggle_mod(iid, yacl["file"] + ".disabled", True)
        c.toggle_mod(iid, controlify["file"] + ".disabled", True)
        with self.assertRaisesRegex(UserError, "Still needed by"):
            c.toggle_mod(iid, api["file"], False)

        lithium = next(m for m in c.list_mods(iid) if m["title"] == "Lithium")
        c.toggle_mod(iid, lithium["file"], False)
        self.assertIn(lithium["file"] + ".disabled", self.mods(iid))
        self.assertEqual(c.update(iid), 0)

        # Unknown jar and a world, then move to a newer Minecraft.
        game = os.path.join(self.instances, iid, "minecraft")
        with open(os.path.join(game, "mods/homemade.jar"), "wb") as f:
            f.write(b"not on modrinth")
        os.makedirs(os.path.join(game, "saves/Castle"))
        with open(os.path.join(game, "saves/Castle/level.dat"), "wb") as f:
            f.write(b"world")
        with self.assertRaisesRegex(UserError, "older"):
            c.upgrade_plan(iid, "1.20.1")
        self.assertIn("homemade.jar", c.upgrade_plan(iid, NEW)["lost"])
        c.upgrade(iid, NEW)
        self.assertEqual(c.list_instances()[0]["minecraft"], NEW)
        self.assertIn("homemade.jar.disabled", self.mods(iid))
        self.assertEqual(sum("lithium" in m and m.endswith(".disabled") for m in self.mods(iid)), 1)
        for row in c._installed(os.path.join(self.instances, iid))[1]:
            if row["version"]:
                self.assertIn(NEW, row["version"]["game_versions"], row["file"])
        backups = os.path.join(self.instances, iid, "world-backups")
        self.assertTrue(os.path.isfile(os.path.join(backups, os.listdir(backups)[0], "Castle/level.dat")))

    def test_default_mods_can_be_left_out(self):
        rows = self.core.default_mods(OLD)
        self.assertTrue(next(r for r in rows if r["controls"])["available"])
        iid = self.core.create("Plain", OLD, "", [core.CONTROLIFY])["id"]
        self.assertNotIn(core.CONTROLIFY, {m["project"] for m in self.core.list_mods(iid)})

    def test_upgrade_without_controller_support(self):
        """If a library Controlify needs is not ready, both are turned off and the move still works."""
        c = self.core
        iid = c.create("Early", OLD)["id"]
        real = c._newer

        def without_yacl(rows, mc):
            return {i: v for i, v in real(rows, mc).items() if v["project_id"] != "1eAoo2KR"}

        with mock.patch.object(c, "_newer", without_yacl):
            self.assertTrue(any(t.startswith("Controlify") for t in c.upgrade_plan(iid, NEW)["lost"]))
            c.upgrade(iid, NEW)
        state = {m["project"]: m["enabled"] for m in c.list_mods(iid)}
        self.assertEqual((state[core.CONTROLIFY], state["1eAoo2KR"], state[defaults.SODIUM]), (False, False, True))
        # Once support arrives, Update fetches the right files and they can be turned on again.
        c.update(iid)
        for pid in ("1eAoo2KR", core.CONTROLIFY):
            c.toggle_mod(iid, next(m["file"] for m in c.list_mods(iid) if m["project"] == pid), True)

    def test_failed_download_changes_nothing(self):
        iid = self.core.create("Safe", OLD)["id"]
        before = self.mods(iid)
        pack = read(os.path.join(self.instances, iid, "mmc-pack.json"))
        with mock.patch.object(core, "download", side_effect=UserError("offline")):
            with self.assertRaises(UserError):
                self.core.upgrade(iid, NEW)
            with self.assertRaises(UserError):
                self.core.create("Half made", OLD)
        self.assertEqual(self.mods(iid), before)
        self.assertEqual(read(os.path.join(self.instances, iid, "mmc-pack.json")), pack)
        self.assertEqual(os.listdir(self.instances), [iid])

    def test_missing_folder_is_an_error_not_an_empty_list(self):
        os.rmdir(self.instances)
        with self.assertRaises(UserError):
            self.core.list_instances()

    def test_paths_cannot_escape(self):
        for bad in ("..", "", "../x", "a/b"):
            with self.assertRaises(UserError):
                self.core.list_mods(bad)

    def test_versions(self):
        v = self.core.minecraft_versions()
        self.assertTrue(next(r for r in v["versions"] if r["version"] == v["default"])["ready"])


class Mods(Base):
    def test_search_add_and_filter(self):
        iid = self.core.create("Mods", OLD)["id"]
        hits = self.core.search_mods(iid, "")
        self.assertGreater(len(hits["hits"]), 10)
        self.assertTrue(self.core.search_mods(iid, "horror")["blocked"])
        for h in self.core.search_mods(iid, "dweller")["hits"]:
            self.assertGreaterEqual(h["downloads"], content_filter.MIN_DOWNLOADS["young"])

        titles = self.core.add_mod(iid, "jade")
        self.assertIn("Jade", " ".join(titles))
        with self.assertRaisesRegex(UserError, "already installed"):
            self.core.add_mod(iid, "jade")

        real = modrinth.projects
        with mock.patch.object(modrinth, "projects", lambda ids: {
            k: {**p, "description": "A scary horror mod"} for k, p in real(ids).items()}):
            with self.assertRaisesRegex(UserError, "blocked by the content filter"):
                self.core.add_mod(iid, "appleskin")


class PluginUpdate(Base):
    def check(self, installed, tag="v0.10.0", digest="sha256:" + "a" * 64):
        asset = {"name": core.RELEASE_ASSET, "digest": digest, "browser_download_url": "https://example.com/x.zip"}
        self.core.version = installed
        with mock.patch.object(core, "get_json", return_value={"tag_name": tag, "assets": [asset]}):
            return self.core.plugin_update()

    def test_plugin_update(self):
        self.assertEqual(self.check("0.9.1")["version"], "0.10.0")
        self.assertIsNone(self.check("0.10.0"))
        self.assertIsNone(self.check("0.11.0"))
        self.assertIsNone(self.check("0.9.1", digest=None))


class Filter(unittest.TestCase):
    def reason(self, level, **p):
        return content_filter.blocked_reason(level, {"title": "", "description": "", "downloads": 10**9, **p})

    def test_levels(self):
        self.assertTrue(self.reason("young", title="Gun Mod"))
        self.assertFalse(self.reason("older", title="Gun Mod"))
        self.assertTrue(self.reason("older", description="lots of gore"))
        self.assertTrue(self.reason("older", body="this is NSFW"))
        self.assertTrue(self.reason("young", downloads=10))
        self.assertFalse(self.reason("off", title="porn", downloads=0))

    def test_default_mods_are_never_blocked(self):
        for pid in core.REQUIRED + core.OPTIONAL:
            self.assertIsNone(self.reason("young", id=pid, title="sexy", downloads=0))
            self.assertIsNone(self.reason("young", project_id=pid, title="sexy", downloads=0))

    def test_harmless_words(self):
        for text in ("Begun", "Essex Middlesex", "skilled", "Farmer's Delight", "burgundy planks"):
            self.assertIsNone(self.reason("young", title=text), text)


class Pin(Base):
    def test_pin_protects_filter(self):
        c = self.core
        c.set_pin("1234", "")
        with mock.patch("time.sleep"):
            for wrong in ("", "0000", None):
                with self.assertRaisesRegex(UserError, "Wrong PIN"):
                    c.set_filter("off", wrong)
            with self.assertRaisesRegex(UserError, "Wrong PIN"):
                c.set_pin("9999", "")
        self.assertEqual(c.set_filter("older", "1234"), {"filter": "older", "has_pin": True})
        self.assertNotIn("1234", read(c.settings_path))
        c.set_shortcuts("1", {"a": {"appid": 5, "name": "A"}})
        self.assertEqual((c.get_shortcuts("1")["a"]["appid"], c.get_shortcuts("2")), (5, {}))
        self.assertTrue(c.get_settings()["has_pin"])


class Server(unittest.TestCase):
    def test_ping(self):
        body = json.dumps({"version": {"name": "Paper 26.2", "protocol": 1}, "description": "x" * 300}).encode()
        inner = b"\x00" + server_ping._varint(len(body)) + body
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)

        def serve():
            conn, _ = listener.accept()
            with conn:
                conn.recv(1024)
                conn.sendall(server_ping._varint(len(inner)) + inner)

        threading.Thread(target=serve, daemon=True).start()
        self.assertEqual(server_ping.ping(f"127.0.0.1:{listener.getsockname()[1]}"), "Paper 26.2")

    def test_match(self):
        known = ["26.4.1", "26.4", "26.2", "1.7.2"]
        for name, want in {"Paper 26.2": "26.2", "Velocity 1.7.2-26.4": "26.4", "26.4.1": "26.4.1", "Fun!": None}.items():
            self.assertEqual(server_ping.match_version(name, known), want)

    def test_addresses(self):
        for bad in ("", "a b", "host:99999", "http://x.com", 'x" --foo'):
            with self.assertRaises(UserError):
                server_ping.parse_address(bad)


if __name__ == "__main__":
    unittest.main()
