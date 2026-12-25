"""Modrinth modpacks (.mrpack), installed the way a player's copy should be."""
import json
import os
import shutil
import urllib.parse
import zipfile
from concurrent.futures import ThreadPoolExecutor

from . import UserError, prism
from .http import download

# The only places Modrinth's format lets a pack download from.
HOSTS = ("cdn.modrinth.com", "github.com", "raw.githubusercontent.com", "gitlab.com")
LOADERS = {"neoforge": "net.neoforged", "fabric-loader": prism.FABRIC, "forge": "net.minecraftforge",
           "quilt-loader": "org.quiltmc.quilt-loader"}
MAX_OVERRIDES = 2 << 30


def _inside(root, name):
    """Pack authors choose these names, so they must not lead out of the game folder."""
    parts = name.split("/")
    if "\\" in name or "\0" in name or ":" in name or any(p in ("", ".", "..") for p in parts):
        raise UserError("The modpack has a file that isn't allowed.")
    return os.path.join(root, *parts)


def install(url, sha512, staging, progress):
    """Build the pack's game folder in staging. Returns (minecraft version, Prism components)."""
    game = os.path.join(staging, "minecraft")
    os.makedirs(game, exist_ok=True)
    file = os.path.join(staging, "pack.mrpack")
    progress("Downloading the modpack")
    download(url, file, sha512, HOSTS)
    try:
        with zipfile.ZipFile(file) as z:
            index = json.loads(z.read("modrinth.index.json"))
            if index["formatVersion"] != 1 or index["game"] != "minecraft":
                raise UserError("This is not a Minecraft modpack.")
            wanted = dict(index["dependencies"])
            mc = wanted.pop("minecraft")
            if len(wanted) != 1 or not set(wanted) <= set(LOADERS):
                raise UserError("This modpack needs something Prism Deck does not know.")
            (loader, version), = wanted.items()
            files = [f for f in index["files"] if f.get("env", {}).get("client") != "unsupported"]
            jobs = [(f["downloads"][0], _inside(game, f["path"]), f["hashes"]["sha512"]) for f in files]
            _overrides(z, game)
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, IndexError) as e:
        raise UserError("The modpack is damaged.") from e
    os.unlink(file)
    for _, target, _ in jobs:
        os.makedirs(os.path.dirname(target), exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        running = [pool.submit(download, *job, HOSTS) for job in jobs]
        try:
            for n, task in enumerate(running, 1):
                progress(f"Downloading {n} of {len(jobs)}")
                task.result()
        except BaseException:
            for task in running:
                task.cancel()
            raise
    return mc, [{"uid": prism.MINECRAFT, "version": mc, "important": True}, {"uid": LOADERS[loader], "version": version}]


def _overrides(z, game):
    total = 0
    for prefix in ("overrides/", "client-overrides/"):  # the second replaces files from the first
        for info in z.infolist():
            if info.is_dir() or not info.filename.startswith(prefix):
                continue
            target = _inside(game, info.filename[len(prefix):])
            total += info.file_size
            if total > MAX_OVERRIDES:
                raise UserError("The modpack is too large.")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
