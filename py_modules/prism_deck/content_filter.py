"""Best-effort content filter.

Modrinth has no age ratings, so this matches words in what authors wrote and
uses popularity as a rough signal. It will miss things and over-block others.
"""
import re

from .defaults import OPTIONAL, REQUIRED

LEVELS = ("young", "older", "off")

# Checked everywhere, including the full mod page.
_ADULT = (
    r"nsfw", r"18\+", r"porn\w*", r"sex", r"sexual\w*", r"sexy", r"erotic\w*", r"hentai", r"nud(?:e|es|ity)",
    r"lewd", r"fetish\w*", r"genitals?", r"strippers?", r"rape", r"cocaine", r"heroin", r"meth", r"suicid\w*",
)
# Checked in the title, summary and tags only: too common in long descriptions.
_OLDER = (
    r"gore", r"gory", r"dismember\w*", r"tortur\w*", r"mutilat\w*", r"drugs?", r"weed", r"cannabis", r"marijuana",
    r"casinos?", r"gambl\w*", r"slot machines?", r"cigarettes?", r"smoking", r"vap(?:e|es|ing)",
)
_YOUNG = (
    r"horror", r"scary", r"scariest", r"terrify\w*", r"creepy(?:pasta)?s?", r"jump ?scares?", r"nightmares?",
    r"haunt\w*", r"disturbing", r"stalk(?:s|er|ers|ing)?", r"demons?", r"demonic", r"satan\w*", r"cults?",
    r"blood\w*", r"corpses?", r"murder\w*", r"kill(?:er|ers)", r"guns?", r"gunfire", r"firearms?", r"rifles?",
    r"pistols?", r"shotguns?", r"warfare", r"nukes?", r"alcohol\w*", r"beer", r"wine", r"vodka", r"drunk\w*",
    r"cruel\w*", r"backrooms?", r"herobrine", r"execut(?:ion|ions|ioner)",
)
MIN_DOWNLOADS = {"young": 50_000, "older": 5_000, "off": 0}


def _rx(words):
    # Letters only as boundaries, so "gun_mod" and "horror2" still match.
    return re.compile(r"(?<![a-z])(?:" + "|".join(words) + r")(?![a-z])", re.I)


_ADULT_RX = _rx(_ADULT)
_OLDER_RX = _rx(_ADULT + _OLDER)
_YOUNG_RX = _rx(_ADULT + _OLDER + _YOUNG)


def _summary_rx(level):
    return _YOUNG_RX if level == "young" else _OLDER_RX


def query_blocked(level, query):
    return level != "off" and bool(_summary_rx(level).search(query))


def blocked_reason(level, project, is_dependency=False):
    """Why this project is hidden at this level, or None. Takes a search hit or a full project."""
    if level == "off" or (project.get("project_id") or project.get("id")) in REQUIRED + OPTIONAL:
        return None
    slug = (project.get("slug") or "").replace("-", " ").replace("_", " ")
    tags = " ".join(project.get("categories") or [])
    summary = " ".join((project.get("title") or "", slug, project.get("description") or "", tags))
    if _summary_rx(level).search(summary) or _ADULT_RX.search(project.get("body") or ""):
        return "it mentions something on the blocked list"
    if level == "young":
        if "cursed" in (project.get("categories") or []):
            return 'it is tagged "cursed"'
        if "epilepsy_triggers" in (project.get("disclosure_types") or []):
            return "it has flashing effects"
    if not is_dependency and (project.get("downloads") or 0) < MIN_DOWNLOADS[level]:
        return "not enough people use it yet"
    return None
