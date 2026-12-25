"""Single-player worlds on disk: describing them, packing them up, and putting them back."""
import os
import re
import shutil
import tarfile
import uuid
import zlib

from . import UserError, nbt

# Minecraft 26.1 moved player files and stopped keeping the owner's own data inside level.dat.
_PLAYER_DIRS = ("players/data", "playerdata")
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_SKIP = {"session.lock"}
MAX_UNPACKED = 20 << 30
MOVED = b" (moved)"


def world_dir(game, folder):
    if not folder or folder in (".", "..") or "/" in folder or "\0" in folder:
        raise UserError("Unknown world.")
    path = os.path.join(game, "saves", folder)
    if os.path.islink(path) or not os.path.isfile(os.path.join(path, "level.dat")):
        raise UserError("That world no longer exists.")
    return path


def _data(root):
    kind, data = root.get(b"Data", (0, None))
    if kind != nbt.COMPOUND:
        raise UserError("A file in this world is damaged.")
    return data


def _uuid(tag):
    if tag and tag[0] == nbt.INT_ARRAY and len(tag[1]) == 16:
        return str(uuid.UUID(bytes=tag[1]))
    return None


def _owner(data):
    if found := _uuid(data.get(b"singleplayer_uuid")):
        return found
    kind, player = data.get(b"Player", (0, None))
    return _uuid(player.get(b"UUID")) if kind == nbt.COMPOUND else None


def _player_dir(path):
    return next((d for d in _PLAYER_DIRS if os.path.isdir(os.path.join(path, d))), None)


def _files(path):
    """Regular files as (full path, path inside the world). Links are left out: they could point anywhere."""
    for folder, dirs, names in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(folder, d)))
        for name in sorted(names):
            full = os.path.join(folder, name)
            if name not in _SKIP and not name.endswith(".decky-tmp") and os.path.isfile(full) and not os.path.islink(full):
                yield full, os.path.relpath(full, path)


def size(path):
    """Bytes in all files that would be sent. 0 if the folder does not exist."""
    return sum(os.path.getsize(full) for full, _ in _files(path))


def describe(path):
    data = _data(nbt.load(os.path.join(path, "level.dat")))
    name = data.get(b"LevelName", (0, b""))
    version = data.get(b"Version", (0, None))
    version = version[1].get(b"Name", (0, b""))[1] if version[0] == nbt.COMPOUND else b""
    folder = _player_dir(path)
    names = os.listdir(os.path.join(path, folder)) if folder else []
    owner = _owner(data)
    players = {n[:-4] for n in names if n.endswith(".dat") and _UUID.fullmatch(n[:-4])}
    return {
        "folder": os.path.basename(path),
        "name": (nbt.decode(name[1]) if name[0] == nbt.STRING else "") or os.path.basename(path),
        "minecraft": version.decode("utf-8", "replace"),
        "bytes": size(path),
        "owner": owner,
        "players": sorted(players | ({owner} if owner else set())),
    }


def list_worlds(game):
    root = os.path.join(game, "saves")
    out = []
    for folder in sorted(os.listdir(root), key=str.lower) if os.path.isdir(root) else []:
        try:
            out.append(describe(world_dir(game, folder)))
        except UserError:
            continue  # not a world, or one Minecraft could not open either
    return out


def pack(folders, out, moved):
    """Stream {name: folder} as a .tar.gz into out. Nothing on disk is changed. moved(bytes) is called along the way."""
    with tarfile.open(fileobj=out, mode="w|gz", bufsize=1 << 18, compresslevel=1, format=tarfile.PAX_FORMAT) as tar:
        for top, folder in folders.items():
            for full, name in _files(folder):
                with open(full, "rb") as f:
                    info = tar.gettarinfo(arcname=f"{top}/{name}", fileobj=f)
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    # A second link to the same file would be sent as a link, which is refused.
                    info.type, info.linkname, info.size = tarfile.REGTYPE, "", os.fstat(f.fileno()).st_size
                    tar.addfile(info, _Counted(f, moved))


class _Counted:
    def __init__(self, file, moved):
        self.file, self.moved = file, moved

    def read(self, size):
        data = self.file.read(size)
        self.moved(len(data))
        return data


def unpack(archive, dest):
    """Unpack world/ from a server's .tar.gz into the new folder dest. Accepts plain files and folders only."""
    os.makedirs(dest)
    total, free = 0, shutil.disk_usage(dest).free
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for info in tar:
                parts = info.name.removeprefix("./").rstrip("/").split("/")
                if parts in ([""], ["."]) and info.isdir():
                    continue
                if any(p in ("", ".", "..") for p in parts) or "\\" in info.name or not (info.isfile() or info.isdir()):
                    raise UserError("The world that came back has a file that isn't allowed.")
                if parts[0] != "world":
                    continue
                target = os.path.join(dest, *parts[1:])
                if info.isdir():
                    os.makedirs(target, exist_ok=True)
                    continue
                total += info.size
                if total > MAX_UNPACKED or total > free - (1 << 30):
                    raise UserError("There is not enough free space for this world.")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with tar.extractfile(info) as src, open(target, "xb") as f:
                    shutil.copyfileobj(src, f, 1 << 20)
    except (tarfile.TarError, OSError, EOFError, zlib.error) as e:
        raise UserError("The world that came back is damaged.") from e
    if not os.path.isfile(os.path.join(dest, "level.dat")):
        raise UserError("What came back is not a Minecraft world.")


def put_back(archive, saves, name, owner):
    """Unpack a world that came back as a new folder in saves. Never replaces a world."""
    os.makedirs(saves, exist_ok=True)
    folder = re.sub(r"[^\w .-]+", "_", name)[:60].strip(" ._") or "World"
    target, n = folder, 2
    while os.path.lexists(os.path.join(saves, target)):
        target, n = f"{folder} ({n})", n + 1
    staging = os.path.join(saves, ".decky-world")
    shutil.rmtree(staging, ignore_errors=True)
    try:
        unpack(archive, staging)
        open_as(staging, owner, name)
        os.rename(staging, os.path.join(saves, target))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return target


def open_as(path, owner, name):
    """Make level.dat open as this player, with what they carried on the server.

    Servers keep the old copy of the owner in level.dat, and single-player prefers it over the player's own file.
    """
    if not _UUID.fullmatch(owner):
        raise UserError("Doodcraft sent an odd player id.")
    level = os.path.join(path, "level.dat")
    root = nbt.load(level)
    data = _data(root)
    file = next((f for d in _PLAYER_DIRS if os.path.isfile(f := os.path.join(path, d, owner + ".dat"))), None)
    data.pop(b"Player", None)
    data.pop(b"singleplayer_uuid", None)
    if os.path.isdir(os.path.join(path, "players")):
        data[b"singleplayer_uuid"] = (nbt.INT_ARRAY, uuid.UUID(owner).bytes)
    elif file:
        data[b"Player"] = (nbt.COMPOUND, nbt.load(file))
    data[b"LevelName"] = (nbt.STRING, nbt.encode(name))
    nbt.save(level, root)


def mark_moved(path):
    """Show in the game's world list that this copy is not the one being played any more."""
    level = os.path.join(path, "level.dat")
    root = nbt.load(level)
    data = _data(root)
    name = data.get(b"LevelName", (nbt.STRING, b""))[1]
    if not name.endswith(MOVED):
        data[b"LevelName"] = (nbt.STRING, name + MOVED)
        nbt.save(level, root)
