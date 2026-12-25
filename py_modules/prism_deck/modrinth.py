"""Modrinth API: search, version choice, and dependency resolution."""
import json

from . import UserError
from .content_filter import blocked_reason, query_blocked
from .http import get_json, post_json

API = "https://api.modrinth.com/v2"
PAGE = 50


def project(pid):
    return get_json(f"{API}/project/{pid}")


def projects(ids):
    ids = sorted(set(ids))
    out = []
    for i in range(0, len(ids), 100):
        out += get_json(f"{API}/projects", {"ids": json.dumps(ids[i : i + 100])})
    return {p["id"]: p for p in out}


def versions(pid, mc=None, loader="fabric"):
    params = {"loaders": json.dumps([loader]), "include_changelog": "false"}
    if mc:
        params["game_versions"] = json.dumps([mc])
    return get_json(f"{API}/project/{pid}/version", params)


def best_version(pid, mc, loader="fabric"):
    """Newest release for this Minecraft version, or the newest beta if there is no release."""
    found = sorted(versions(pid, mc, loader), key=lambda v: v["date_published"], reverse=True)
    for kind in ("release", "beta", "alpha"):
        for v in found:
            if v["version_type"] == kind:
                return v
    return None


def supported_minecraft(pid):
    out = set()
    for v in versions(pid):
        if v["version_type"] != "alpha":
            out.update(v["game_versions"])
    return out


def by_hash(hashes):
    if not hashes:
        return {}
    return post_json(f"{API}/version_files", {"hashes": hashes, "algorithm": "sha1"})


def latest_by_hash(hashes, mc, kinds):
    if not hashes:
        return {}
    return post_json(
        f"{API}/version_files/update",
        {"hashes": hashes, "algorithm": "sha1", "loaders": ["fabric"], "game_versions": [mc], "version_types": kinds},
    )


def main_file(version):
    files = version["files"]
    return next((f for f in files if f.get("primary")), files[0])


def resolve(pids, mc, have=(), loader="fabric"):
    """Versions to install for pids plus every required dependency not already in have."""
    have, picked, queue = set(have), {}, list(pids)
    while queue:
        pid = queue.pop(0)
        if pid in have or pid in picked:
            continue
        version = best_version(pid, mc, loader)
        if version is None:
            raise UserError(f"{project(pid)['title']} is not available for Minecraft {mc}.")
        if version["project_id"] in have or version["project_id"] in picked:
            continue
        picked[version["project_id"]] = version
        queue += required_deps(version)
    everything = have | set(picked)
    for version in picked.values():
        for dep in version["dependencies"]:
            clash = dep.get("project_id")
            if dep["dependency_type"] == "incompatible" and not dep.get("version_id") and clash in everything:
                raise UserError(f"{version['name']} does not work together with {project(clash)['title']}.")
    return list(picked.values())


def required_deps(version):
    out = []
    for dep in version["dependencies"]:
        if dep["dependency_type"] != "required":
            continue
        if dep.get("project_id"):
            out.append(dep["project_id"])
        elif dep.get("version_id"):
            out.append(get_json(f"{API}/version/{dep['version_id']}")["project_id"])
    return out


def search(query, mc, level, offset=0, want=20):
    """One page of allowed results. Skips past filtered hits, up to a few API pages."""
    if query_blocked(level, query):
        return {"hits": [], "next": None, "blocked": True}
    facets = [["project_type:mod"], ["categories:fabric"], [f"versions:{mc}"], ["client_side!=unsupported"]]
    hits = []
    for _ in range(4):
        page = get_json(
            f"{API}/search",
            {"query": query, "facets": json.dumps(facets), "limit": PAGE, "offset": offset,
             "index": "relevance" if query else "downloads"},
        )
        for i, h in enumerate(page["hits"]):
            if blocked_reason(level, h):
                continue
            hits.append({
                "id": h["project_id"], "title": h["title"], "description": h["description"],
                "icon": h.get("icon_url") or "", "downloads": h["downloads"],
                "needs_server": h.get("server_side") == "required",
            })
            if len(hits) == want:
                return {"hits": hits, "next": offset + i + 1, "blocked": False}
        offset += PAGE
        if offset >= page["total_hits"]:
            return {"hits": hits, "next": None, "blocked": False}
    return {"hits": hits, "next": offset, "blocked": False}
