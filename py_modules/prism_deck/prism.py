"""Prism Launcher's files on disk: where instances live and how they are described."""
import json
import os
import re
import struct

from . import UserError

FLATPAK_ID = "org.prismlauncher.PrismLauncher"
FABRIC = "net.fabricmc.fabric-loader"
MINECRAFT = "net.minecraft"
OTHER_LOADERS = {"net.neoforged": "NeoForge", "net.minecraftforge": "Forge", "org.quiltmc.quilt-loader": "Quilt"}


def _unescape(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = value[1:-1]
    return re.sub(
        r"\\(?:x([0-9a-fA-F]{1,4})|(.))",
        lambda m: chr(int(m[1], 16)) if m[1] else {"n": "\n", "t": "\t", "r": "\r"}.get(m[2], m[2]),
        value,
    )


def _escape(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def read_cfg(path):
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                key, sep, value = line.partition("=")
                if sep and not line.startswith(("#", ";", "[")):
                    out.setdefault(key.strip(), _unescape(value))
    except FileNotFoundError:
        pass
    return out


def write_atomic(path, text):
    tmp = path + ".decky-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_cfg(path, values):
    write_atomic(path, "[General]\n" + "".join(f"{k}={_escape(v)}\n" for k, v in values.items()))


def data_root(home):
    root = os.path.join(home, ".var/app", FLATPAK_ID, "data/PrismLauncher")
    if not os.path.isfile(os.path.join(root, "prismlauncher.cfg")):
        raise UserError("Prism Launcher is not set up. Open it once in Desktop Mode and sign in.")
    return root


def instances_dir(home):
    root = data_root(home)
    configured = read_cfg(os.path.join(root, "prismlauncher.cfg")).get("InstanceDir") or "instances"
    path = os.path.join(root, configured)
    # Raise rather than report "no instances": sync removes library entries for missing ones.
    if not os.path.isdir(path):
        raise UserError("Prism's instance folder is missing. Is the SD card inserted?")
    return path


def instance_path(home, iid):
    if not iid or iid in (".", "..") or "/" in iid or "\0" in iid:
        raise UserError("Unknown instance.")
    path = os.path.join(instances_dir(home), iid)
    if not os.path.isfile(os.path.join(path, "instance.cfg")):
        raise UserError("That instance no longer exists.")
    return path


def game_dir(path):
    plain, dotted = os.path.join(path, "minecraft"), os.path.join(path, ".minecraft")
    return dotted if os.path.isdir(dotted) and not os.path.isdir(plain) else plain


def read_pack(path):
    try:
        with open(os.path.join(path, "mmc-pack.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"formatVersion": 1, "components": []}


def component_versions(path):
    return {c.get("uid"): c.get("version") or c.get("cachedVersion") for c in read_pack(path)["components"]}


def new_pack(mc, loader):
    # Prism fills in LWJGL and Fabric's intermediary mappings on first launch.
    return {
        "formatVersion": 1,
        "components": [
            {"uid": MINECRAFT, "version": mc, "important": True},
            {"uid": FABRIC, "version": loader},
        ],
    }


def write_pack(path, pack):
    write_atomic(os.path.join(path, "mmc-pack.json"), json.dumps(pack, indent=4))


def set_versions(path, mc, loader):
    """Change versions, dropping resolved dependencies so Prism works them out again."""
    pack = read_pack(path)
    if component_versions(path).get(MINECRAFT) != mc:
        pack["components"] = [c for c in pack["components"] if not c.get("dependencyOnly")]
    for c in pack["components"]:
        wanted = {MINECRAFT: mc, FABRIC: loader}.get(c.get("uid"))
        if wanted and c.get("version") != wanted:
            c["version"] = wanted
            for key in [k for k in c if k.startswith("cached")]:
                del c[key]
    write_pack(path, pack)


def is_running(path):
    """True if a game process mentions this instance's folder."""
    needle = os.path.realpath(path).encode() + b"/"
    plain = path.encode() + b"/"
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return False
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read()
        except OSError:
            continue
        if needle in cmd or plain in cmd:
            return True
    return False


def describe(path):
    cfg = read_cfg(os.path.join(path, "instance.cfg"))
    comps = component_versions(path)
    loader = "Fabric" if FABRIC in comps else next((n for u, n in OTHER_LOADERS.items() if u in comps), None)
    joins = cfg.get("JoinServerOnLaunch", "").lower() == "true"
    return {
        "id": os.path.basename(path),
        "name": cfg.get("name") or os.path.basename(path),
        "minecraft": comps.get(MINECRAFT) or "?",
        "loader": loader,
        "server": cfg.get("JoinServerOnLaunchAddress", "") if joins else "",
    }


def list_instances(home):
    base = instances_dir(home)
    out = []
    for name in sorted(os.listdir(base), key=str.lower):
        path = os.path.join(base, name)
        if not name.startswith(".") and os.path.isfile(os.path.join(path, "instance.cfg")):
            out.append(describe(path))
    return out


def servers_dat(name, address):
    """servers.dat (uncompressed NBT) with one entry, so the server is in the multiplayer list."""
    def s(text):
        raw = text.encode("utf-8")
        return struct.pack(">H", len(raw)) + raw

    entry = b"\x08" + s("name") + s(name) + b"\x08" + s("ip") + s(address) + b"\x00"
    return b"\x0a" + s("") + b"\x09" + s("servers") + b"\x0a" + struct.pack(">i", 1) + entry + b"\x00"
