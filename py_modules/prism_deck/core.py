"""What the plugin can do. Blocking code: main.py runs it in a worker thread."""
import contextlib
import hashlib
import hmac
import json
import os
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import UserError, modrinth, packs, prism, server_ping, worlds
from .cloud import Cloud
from .content_filter import LEVELS, blocked_reason
from .defaults import CONTROLIFY, OPTIONAL, REQUIRED
from .http import download, get_json

MOJANG = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
FABRIC_META = "https://meta.prismlauncher.org/v1/net.fabricmc.fabric-loader/index.json"

REPO = "jinthagerman/prism-deck"
RELEASE_ASSET = "prism-deck.zip"

KEEP_BACKUPS = 3
OPTIONS_TXT = """\
onboardAccessibility:false
tutorialStep:none
joinedFirstServer:true
skipMultiplayerWarning:true
fullscreen:true
guiScale:3
renderDistance:10
simulationDistance:8
maxFps:60
"""


def _ver(text):
    return tuple(int(n) for n in re.findall(r"\d+", text or ""))


class Core:
    def __init__(self, home, settings_dir, progress=lambda text: None, version="0"):
        self.home = home
        self.settings_path = os.path.join(settings_dir, "settings.json")
        self.progress = progress
        self.version = version
        self.lock = threading.RLock()  # one change at a time
        self._hashes = {}
        self.cloud = Cloud(self)

    # ---- settings and parental lock ----

    def _settings(self):
        try:
            with open(self.settings_path, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {}
        except ValueError as e:
            # Do not fall back to defaults: that would silently drop the PIN.
            raise UserError("The plugin's settings file is damaged.") from e

    def _save(self, settings):
        os.makedirs(os.path.dirname(self.settings_path), exist_ok=True)
        # Holds the doodcraft sign-in, so nobody else may read it.
        prism.write_atomic(self.settings_path, json.dumps(settings, indent=2), 0o600)

    def get_settings(self):
        s = self._settings()
        return {"filter": s.get("filter", "young"), "has_pin": bool(s.get("pin"))}

    @staticmethod
    def _hash_pin(pin, salt):
        return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()

    def _check_pin(self, settings, pin):
        stored = settings.get("pin")
        if stored and not hmac.compare_digest(stored["hash"], self._hash_pin(pin or "", stored["salt"])):
            time.sleep(1)
            raise UserError("Wrong PIN.")

    def set_filter(self, level, pin):
        if level not in LEVELS:
            raise UserError("Unknown filter level.")
        with self.lock:
            s = self._settings()
            self._check_pin(s, pin)
            s["filter"] = level
            self._save(s)
        return self.get_settings()

    def set_pin(self, new_pin, old_pin):
        if new_pin and not re.fullmatch(r"\d{4,8}", new_pin):
            raise UserError("Use 4 to 8 digits.")
        with self.lock:
            s = self._settings()
            self._check_pin(s, old_pin)
            if new_pin:
                salt = os.urandom(16).hex()
                s["pin"] = {"salt": salt, "hash": self._hash_pin(new_pin, salt)}
            else:
                s.pop("pin", None)
            self._save(s)
        return self.get_settings()

    # Library entries belong to a Steam account, so the map is kept per account.
    def get_shortcuts(self, steam_id):
        return self._settings().get("shortcuts", {}).get(str(steam_id), {})

    def set_shortcuts(self, steam_id, shortcuts):
        with self.lock:
            s = self._settings()
            s.setdefault("shortcuts", {})[str(steam_id)] = shortcuts
            self._save(s)

    # ---- plugin updates ----

    def plugin_update(self):
        """The newest published release if it is newer than this one, in the form Decky's installer wants."""
        release = get_json(f"https://api.github.com/repos/{REPO}/releases/latest")
        version = release["tag_name"].removeprefix("v")
        if _ver(version) <= _ver(self.version):
            return None
        asset = next((a for a in release["assets"] if a["name"] == RELEASE_ASSET), None)
        kind, _, digest = ((asset or {}).get("digest") or "").partition(":")
        if kind != "sha256" or not re.fullmatch(r"[0-9a-f]{64}", digest):
            return None  # never offer an update that cannot be verified
        return {"version": version, "url": asset["browser_download_url"], "sha256": digest}

    # ---- versions ----

    def _releases(self):
        return [v["id"] for v in get_json(MOJANG)["versions"] if v["type"] == "release"]

    def _loader(self):
        found = get_json(FABRIC_META)["versions"]
        return next((v for v in found if v.get("recommended")), found[0])["version"]

    def _deck_ready(self):
        sets = [modrinth.supported_minecraft(p) for p in REQUIRED]
        return set.intersection(*sets)

    def minecraft_versions(self):
        """Newest first. 'ready' means the controller mod supports it."""
        ready = self._deck_ready()
        fabric = {g for g in self._releases() if _ver(g) >= (1, 16, 5)}
        rows = [{"version": v, "ready": v in ready} for v in self._releases() if v in fabric]
        return {"versions": rows, "default": next((r["version"] for r in rows if r["ready"]), None)}

    def default_mods(self, mc):
        """The default mods, and whether each one supports this Minecraft version yet."""
        ids = REQUIRED + OPTIONAL
        info = modrinth.projects(ids)
        with ThreadPoolExecutor(4) as pool:
            found = list(pool.map(lambda pid: modrinth.best_version(pid, mc), ids))
        return [{"id": pid, "title": info[pid]["title"], "available": bool(v), "controls": pid == CONTROLIFY}
                for pid, v in zip(ids, found)]

    def check_server(self, address):
        name = server_ping.ping(address)
        version = server_ping.match_version(name, self._releases())
        return {"name": name[:80], "version": version, "ready": version in self._deck_ready()}

    # ---- instances ----

    def list_instances(self):
        return prism.list_instances(self.home)

    def _open(self, iid, changing=False):
        path = prism.instance_path(self.home, iid)
        info = prism.describe(path)
        if changing:
            if info["loader"] != "Fabric":
                raise UserError("Mods can only be managed on Fabric instances.")
            if prism.is_running(path):
                raise UserError("Close the game first.")
        return path, info

    def _new_name(self, name):
        name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[:40]
        if not name:
            raise UserError("Give it a name first.")
        if any(i["name"].lower() == name.lower() for i in prism.list_instances(self.home)):
            raise UserError("There is already an instance with that name.")
        return name

    @contextlib.contextmanager
    def _building(self, name, server=""):
        """Yields (staging folder, folder name). The instance appears in Prism only if the block finishes."""
        base = prism.instances_dir(self.home)
        # Plain ASCII folder name: it goes into the Steam launch options.
        slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "minecraft"
        iid, n = slug, 2
        while os.path.exists(os.path.join(base, iid)):
            iid, n = f"{slug}-{n}", n + 1
        # Build beside the others without instance.cfg, so Prism ignores it until it is complete.
        staging = os.path.join(base, f".decky-new-{iid}")
        shutil.rmtree(staging, ignore_errors=True)
        try:
            game = os.path.join(staging, "minecraft")
            os.makedirs(os.path.join(game, "mods"))
            yield staging, iid
            options = os.path.join(game, "options.txt")
            if not os.path.exists(options):
                with open(options, "w", encoding="utf-8") as f:
                    f.write(OPTIONS_TXT)
            cfg = {
                "ConfigVersion": "1.3", "InstanceType": "OneSix", "name": name, "iconKey": "default",
                "OverrideMemory": True, "MinMemAlloc": 512, "MaxMemAlloc": 4096,
            }
            if server:
                cfg.update(JoinServerOnLaunch=True, JoinServerOnLaunchAddress=server)
                with open(os.path.join(game, "servers.dat"), "wb") as f:
                    f.write(prism.servers_dat(name, server))
            prism.write_cfg(os.path.join(staging, "instance.cfg"), cfg)
            os.rename(staging, os.path.join(base, iid))
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    def create(self, name, mc, server="", without=()):
        server = server.strip()
        if server:
            server_ping.parse_address(server)
        with self.lock:
            name = self._new_name(name)
            if mc not in self._releases():
                raise UserError(f"Unknown Minecraft version {mc}.")
            self.progress("Finding mods")
            wanted, skipped = [], []
            for pid in REQUIRED + OPTIONAL:
                if pid in without:
                    continue
                if modrinth.best_version(pid, mc):
                    wanted.append(pid)
                else:
                    skipped.append(modrinth.project(pid)["title"])
            picked = modrinth.resolve(wanted, mc) if wanted else []
            with self._building(name, server) as (staging, iid):
                self._fetch(picked, os.path.join(staging, "minecraft/mods"))
                prism.write_pack(staging, prism.new_pack(mc, self._loader()))
        return {"id": iid, "name": name, "skipped": skipped}

    def make_for_world(self, name, spec, server="", source=None, fill=None):
        """An instance that fits a doodcraft world, as described by spec.

        source: an instance to copy the game from, without its worlds. fill(game folder) can add to it at the end.
        """
        if server:
            server_ping.parse_address(server)
        with self.lock:
            taken = {i["name"].lower() for i in prism.list_instances(self.home)}
            title, n = name, 2
            while title.lower() in taken:
                title, n = f"{name} {n}", n + 1
            title = self._new_name(title)
            skipped = []
            with self._building(title, server) as (staging, iid):
                game = os.path.join(staging, "minecraft")
                if source:
                    self._copy_game(source, staging)
                elif spec.get("pack"):
                    pack = spec["pack"]
                    if not pack.get("url") or not pack.get("sha512"):
                        raise UserError(f"Install {pack['title']} {pack['version']} in Prism first. "
                                        "This world is too old for Prism Deck to do it.")
                    _, components = packs.install(pack["url"], pack["sha512"], staging, self.progress)
                    prism.write_pack(staging, {"formatVersion": 1, "components": components})
                    skipped = self._add_defaults(staging, [CONTROLIFY])
                else:
                    self._from_spec(staging, spec)
                    skipped = self._add_defaults(staging, REQUIRED + OPTIONAL)
                if fill:
                    fill(game)
        return {"id": iid, "name": title, "skipped": skipped}

    def _from_spec(self, staging, spec):
        mc, loader, version = spec.get("minecraft"), spec.get("loader") or "fabric", spec.get("loaderVersion")
        if mc not in self._releases():
            raise UserError("Doodcraft doesn't know this world's Minecraft version yet. Try again in a minute.")
        if loader not in ("fabric", "neoforge") or (loader == "neoforge" and not version):
            raise UserError("Prism Deck can't make an instance for this world.")
        pack = prism.new_pack(mc, self._loader())
        if loader == "neoforge":
            pack["components"][1] = {"uid": "net.neoforged", "version": version}
        elif _ver(version) > _ver(pack["components"][1]["version"]):
            pack["components"][1]["version"] = version
        prism.write_pack(staging, pack)
        self._fetch([{"name": m["file"], "files": [{"filename": m["file"], "url": m["url"], "hashes": {"sha512": m["sha512"]}}]}
                     for m in spec["mods"]], os.path.join(staging, "minecraft/mods"))

    def _add_defaults(self, path, wanted):
        """Add those of the default mods that exist for this instance. Returns the titles of the others."""
        info = prism.describe(path)
        mc, loader = info["minecraft"], info["loader"].lower()
        folder, rows = self._installed(path)
        have = {r["version"]["project_id"] for r in rows if r["version"]}
        add, skipped = [], []
        for pid in wanted:
            if pid in have:
                continue
            if modrinth.best_version(pid, mc, loader):
                add.append(pid)
            else:
                skipped.append(modrinth.project(pid)["title"])
        self._fetch(modrinth.resolve(add, mc, have, loader), folder)
        return skipped

    def _copy_game(self, source, staging):
        path, _ = self._open(source)
        self.progress("Copying the instance")
        game, leave = prism.game_dir(path), {"saves", "logs", "crash-reports", "screenshots", "servers.dat", "servers.dat_old"}
        shutil.copytree(game, os.path.join(staging, "minecraft"), symlinks=True, dirs_exist_ok=True,
                        ignore=lambda folder, names: leave & set(names) if folder == game else set())
        shutil.copy2(os.path.join(path, "mmc-pack.json"), staging)

    def list_worlds(self, iid):
        path, _ = self._open(iid)
        return worlds.list_worlds(prism.game_dir(path))

    # ---- mods ----

    def _fetch(self, versions, folder):
        """Download versions into folder. Returns the file names."""
        names = []
        for i, v in enumerate(versions, 1):
            self.progress(f"Downloading {i} of {len(versions)}: {v['name']}")
            f = modrinth.main_file(v)
            name = os.path.basename(f["filename"])
            if not name.endswith(".jar") or name != f["filename"] or name.startswith("."):
                raise UserError(f"{v['name']} has an unexpected file type.")
            download(f["url"], os.path.join(folder, name), f["hashes"]["sha512"])
            names.append(name)
        return names

    def _sha1(self, path):
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
        if key not in self._hashes:
            h = hashlib.sha1()
            with open(path, "rb") as f:
                while chunk := f.read(1 << 20):
                    h.update(chunk)
            self._hashes[key] = h.hexdigest()
        return self._hashes[key]

    def _installed(self, path):
        """Every jar in the mods folder, matched to Modrinth by hash where possible."""
        folder = os.path.join(prism.game_dir(path), "mods")
        names = os.listdir(folder) if os.path.isdir(folder) else []
        rows = []
        for name in sorted(names, key=str.lower):
            full = os.path.join(folder, name)
            if name.endswith((".jar", ".jar.disabled")) and os.path.isfile(full):
                rows.append({"file": name, "enabled": name.endswith(".jar"), "sha1": self._sha1(full)})
        known = modrinth.by_hash([r["sha1"] for r in rows])
        for r in rows:
            r["version"] = known.get(r["sha1"])
        return folder, rows

    def list_mods(self, iid):
        path, _ = self._open(iid)
        _, rows = self._installed(path)
        info = modrinth.projects([r["version"]["project_id"] for r in rows if r["version"]])
        out = []
        for r in rows:
            v = r["version"]
            p = info.get(v["project_id"]) if v else None
            out.append({
                "file": r["file"], "enabled": r["enabled"], "project": p["id"] if p else None,
                "title": p["title"] if p else r["file"].split(".jar")[0],
                "version": v["version_number"] if v else "", "icon": (p.get("icon_url") or "") if p else "",
                "controls": bool(p) and p["id"] == CONTROLIFY,
            })
        return sorted(out, key=lambda m: m["title"].lower())

    def search_mods(self, iid, query, offset=0):
        _, info = self._open(iid)
        return modrinth.search(query.strip(), info["minecraft"], self.get_settings()["filter"], offset)

    def add_mod(self, iid, pid):
        with self.lock:
            path, info = self._open(iid, changing=True)
            folder, rows = self._installed(path)
            # Turned-off mods do not satisfy dependencies.
            have = {r["version"]["project_id"] for r in rows if r["version"] and r["enabled"]}
            off = {r["version"]["project_id"]: r["file"] for r in rows if r["version"] and not r["enabled"]}
            pid = modrinth.project(pid)["id"]
            if pid in have or pid in off:
                raise UserError("That mod is already installed.")
            level = self.get_settings()["filter"]
            self.progress("Checking mod")
            picked = modrinth.resolve([pid], info["minecraft"], have)
            details = modrinth.projects([v["project_id"] for v in picked])
            for v in picked:
                p = details[v["project_id"]]
                reason = blocked_reason(level, p, is_dependency=p["id"] != pid)
                if reason:
                    raise UserError(f"{p['title']} is blocked by the content filter because {reason}.")
            old = [off[v["project_id"]] for v in picked if v["project_id"] in off]
            self._swap(path, folder, picked, old)
            return [details[v["project_id"]]["title"] for v in picked]

    def _find(self, path, file):
        folder, rows = self._installed(path)
        row = next((r for r in rows if r["file"] == file), None)
        if not row:
            raise UserError("That mod is no longer there.")
        return folder, rows, row

    def _check_not_needed(self, rows, row):
        if not row["version"]:
            return
        pid = row["version"]["project_id"]
        users = [
            r["version"]["project_id"] for r in rows
            if r["enabled"] and r["version"] and r is not row and pid in modrinth.required_deps(r["version"])
        ]
        if users:
            names = ", ".join(p["title"] for p in modrinth.projects(users).values())
            raise UserError(f"Still needed by: {names}.")

    @staticmethod
    def _check_needs(rows, row):
        if not row["version"]:
            return
        on = {r["version"]["project_id"] for r in rows if r["version"] and r["enabled"]}
        missing = [d for d in modrinth.required_deps(row["version"]) if d not in on]
        if missing:
            names = ", ".join(p["title"] for p in modrinth.projects(missing).values())
            raise UserError(f"This mod needs {names}. Turn on or add that first.")

    def remove_mod(self, iid, file):
        with self.lock:
            path, _ = self._open(iid, changing=True)
            folder, rows, row = self._find(path, file)
            self._check_not_needed(rows, row)
            self._drop(folder, file)

    def toggle_mod(self, iid, file, enabled):
        with self.lock:
            path, info = self._open(iid, changing=True)
            folder, rows, row = self._find(path, file)
            if row["enabled"] == enabled:
                return
            if enabled:
                if row["version"] and info["minecraft"] not in row["version"]["game_versions"]:
                    raise UserError(f"This mod is not made for Minecraft {info['minecraft']}. Try Update first.")
                self._check_needs(rows, row)
                target = file[: -len(".disabled")]
            else:
                self._check_not_needed(rows, row)
                target = file + ".disabled"
            os.replace(os.path.join(folder, file), os.path.join(folder, target))

    @staticmethod
    def _drop(folder, file):
        os.unlink(os.path.join(folder, file))
        # Prism keeps a small description per mod it installed itself. Remove the matching one.
        index = os.path.join(folder, ".index")
        jar = file[: -len(".disabled")] if file.endswith(".disabled") else file
        for name in os.listdir(index) if os.path.isdir(index) else []:
            meta = os.path.join(index, name)
            if name.endswith(".pw.toml"):
                with open(meta, encoding="utf-8", errors="replace") as f:
                    found = re.search(r"^filename\s*=\s*(['\"])(.*)\1\s*$", f.read(), re.M)
                if found and found[2] == jar:
                    os.unlink(meta)

    def _swap(self, path, folder, new_versions, old_files, disabled=(), before=None):
        """Download everything first, then replace files, so a failed download changes nothing."""
        staging = os.path.join(path, ".decky-staging")
        shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging)
        try:
            names = self._fetch(new_versions, staging)
            if before:
                before()
            os.makedirs(folder, exist_ok=True)
            for file in old_files:
                self._drop(folder, file)
            for v, name in zip(new_versions, names):
                suffix = ".disabled" if v["project_id"] in disabled else ""
                os.replace(os.path.join(staging, name), os.path.join(folder, name + suffix))
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    # ---- updates ----

    def _newer(self, rows, mc):
        """{row index: newer version} for the given Minecraft version."""
        known = {i: r for i, r in enumerate(rows) if r["version"]}
        stable = modrinth.latest_by_hash([r["sha1"] for r in known.values()], mc, ["release"])
        # Look at betas only where a beta is installed, or where no release fits.
        rest = [r["sha1"] for r in known.values()
                if r["version"]["version_type"] != "release" or r["sha1"] not in stable]
        beta = modrinth.latest_by_hash(rest, mc, ["release", "beta", "alpha"])
        out = {}
        for i, r in known.items():
            fits = mc in r["version"]["game_versions"]
            best = beta.get(r["sha1"]) or stable.get(r["sha1"])
            if best and best["id"] != r["version"]["id"]:
                if not fits or best["date_published"] > r["version"]["date_published"]:
                    out[i] = best
        return out

    def _apply(self, path, rows, folder, newer, mc, before=None):
        off = {r["version"]["project_id"] for r in rows if r["version"] and not r["enabled"]}
        have = {r["version"]["project_id"] for r in rows if r["version"]}
        deps = [d for i, v in newer.items() if rows[i]["enabled"] for d in modrinth.required_deps(v)]
        extra = modrinth.resolve([d for d in deps if d not in have], mc, have)
        old = [rows[i]["file"] for i in newer]
        self._swap(path, folder, list(newer.values()) + extra, old, off, before)
        return len(newer) + len(extra)

    def _best_loader(self, path):
        current, latest = prism.component_versions(path).get(prism.FABRIC), self._loader()
        return latest if _ver(latest) > _ver(current) else current

    def update(self, iid):
        """Update mods and Fabric. Never changes the Minecraft version."""
        with self.lock:
            path, info = self._open(iid, changing=True)
            self.progress("Checking for updates")
            folder, rows = self._installed(path)
            mc = info["minecraft"]
            count = self._apply(path, rows, folder, self._newer(rows, mc), mc)
            prism.set_versions(path, mc, self._best_loader(path))
            return count

    def upgrade_plan(self, iid, target):
        """Which mods would be turned off by moving to target."""
        path, info = self._open(iid)
        releases = self._releases()
        if target not in releases:
            raise UserError(f"Unknown Minecraft version {target}.")
        if info["minecraft"] in releases and releases.index(target) >= releases.index(info["minecraft"]):
            raise UserError("Worlds cannot be moved to an older Minecraft version.")
        _, rows = self._installed(path)
        lost = self._unfit(rows, self._newer(rows, target), target)
        info = modrinth.projects([rows[i]["version"]["project_id"] for i in lost if rows[i]["version"]])
        return {"lost": [info[rows[i]["version"]["project_id"]]["title"] if rows[i]["version"] else rows[i]["file"]
                         for i in lost if rows[i]["enabled"]]}

    @staticmethod
    def _unfit(rows, newer, target):
        """Rows that cannot run on target, including mods whose own requirements cannot. Drops them from newer."""
        lost = [i for i, r in enumerate(rows)
                if i not in newer and not (r["version"] and target in r["version"]["game_versions"])]
        while True:
            gone = {rows[i]["version"]["project_id"] for i in lost if rows[i]["version"]}
            more = [i for i, r in enumerate(rows) if i not in lost and r["version"]
                    and gone & set(modrinth.required_deps(newer.get(i) or r["version"]))]
            if not more:
                return sorted(lost)
            lost += more
            for i in more:
                newer.pop(i, None)

    def upgrade(self, iid, target):
        """Move to a newer Minecraft version: back up worlds, update mods, turn off what does not fit."""
        with self.lock:
            path, _ = self._open(iid, changing=True)
            self.upgrade_plan(iid, target)
            folder, rows = self._installed(path)
            newer = self._newer(rows, target)
            lost = self._unfit(rows, newer, target)
            loader = self._best_loader(path)

            def before():
                self.progress("Backing up worlds")
                self._backup(path)
                for i in lost:
                    if rows[i]["enabled"]:
                        full = os.path.join(folder, rows[i]["file"])
                        os.replace(full, full + ".disabled")
                prism.set_versions(path, target, loader)

            return self._apply(path, rows, folder, newer, target, before)

    def _backup(self, path):
        saves = os.path.join(prism.game_dir(path), "saves")
        if not os.path.isdir(saves) or not os.listdir(saves):
            return
        size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(saves) for f in fs)
        if shutil.disk_usage(path).free < size + (1 << 30):
            raise UserError("Not enough free space to back up the worlds first.")
        root = os.path.join(path, "world-backups")
        os.makedirs(root, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S") + "-" + prism.describe(path)["minecraft"]
        partial = os.path.join(root, name + ".partial")
        shutil.copytree(saves, partial)
        os.rename(partial, os.path.join(root, name))
        done = sorted(d for d in os.listdir(root) if re.fullmatch(r"\d{8}-\d{6}-[\w.]+", d) and not d.endswith(".partial"))
        for old in done[:-KEEP_BACKUPS]:
            shutil.rmtree(os.path.join(root, old))
