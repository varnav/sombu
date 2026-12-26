"""Open filament databases for `soma filament`: temperatures, density, drying and data sheet values of filaments of every
brand.

Two sources, one the fallback of the other: the Open Filament Database (more fields, data sheet values with their
source), and SpoolmanDB when the first cannot be reached. Both are MIT licensed. A download is kept for a week in the app
data (`filament-db/`), reduced to what the lookup shows. The order in load():

1. the first source from the cache when it is not older than a week, otherwise downloaded;
2. the second one the same way;
3. when neither answers, whatever the cache still has, however old, with a note about its age.

A source that did not answer is not asked again for an hour, so that working offline does not cost a timeout per lookup.
`update()` (`soma filament --update`, Export > "Update filament data" in the app) asks both sources now, whatever the
age. A failed or implausible download never replaces what is in the cache.
"""
import json
import os
import re
import time
from pathlib import Path

TTL = 7 * 24 * 3600
RETRY = 3600
TIMEOUT = 30
MAX_BYTES = 64 * 1024 * 1024
# Version of the reduced records in the cache: another number is downloaded again
FORMAT = 1
# Fewer records than this is no filament database but an error page or a changed format
MIN_RECORDS = 20


class DbError(Exception):
    pass


def _num(v):
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n == n and abs(n) != float("inf") else None


def _span(lo, hi):
    """[low, high] from two values of which one may be missing, or None. 0 counts as not given."""
    vals = [n for n in (_num(lo), _num(hi)) if n]
    return [min(vals), max(vals)] if vals else None


def _text(v):
    return " ".join(str(v).split()) if isinstance(v, (str, int, float)) else ""


def _put(rec, **values):
    rec.update({k: v for k, v in values.items() if v not in (None, "", [])})
    return rec


# --- Open Filament Database ---------------------------------------------------------------------------------------

# Property of the data sheet values -> the key in our records. Direction "XY" and "Z" get a suffix of their own
_MECHANICAL = {"tensile_strength": "strength", "tensile_modulus": "modulus", "heat_deflection_045": "hdt"}
_TO_MPA = {"MPa": 1.0, "GPa": 1000.0, "psi": 0.00689476}


def _mechanical(values):
    out = {}
    for m in values if isinstance(values, list) else []:
        if not isinstance(m, dict) or m.get("property") not in _MECHANICAL:
            continue
        key, v = _MECHANICAL[m["property"]], _num(m.get("value"))
        if v is None:
            continue
        if key != "hdt":
            if m.get("unit") not in _TO_MPA:
                continue
            v = round(v * _TO_MPA[m["unit"]], 1)
            key += {"XY": "_xy", "Z": "_z"}.get(m.get("direction"), "")
        out.setdefault(key, v)
    return out


def _parse_ofd(data):
    brands = {b.get("id"): _text(b.get("name")) for b in data["brands"] if isinstance(b, dict)}
    out = []
    for f in data["filaments"]:
        if not isinstance(f, dict) or not _text(f.get("name")):
            continue
        rec = dict(brand=brands.get(f.get("brand_id"), ""), name=_text(f["name"]), material=_text(f.get("material")))
        chamber = _span(f.get("min_chamber_temperature"), f.get("max_chamber_temperature")) or _span(f.get("chamber_temperature"), None)
        sheet = f.get("data_sheet_url")
        _put(rec, density=_num(f.get("density")),
             nozzle=_span(f.get("min_print_temperature"), f.get("max_print_temperature")),
             bed=_span(f.get("min_bed_temperature"), f.get("max_bed_temperature")),
             dry=_span(f.get("dry_temperature"), f.get("max_dry_temperature")), dry_time=_num(f.get("dry_time")),
             chamber=chamber, flow=_num(f.get("max_volumetric_speed")),
             sheet=sheet if isinstance(sheet, str) and sheet.startswith("https://") else None,
             discontinued=True if f.get("discontinued") is True else None, **_mechanical(f.get("mechanical")))
        out.append(rec)
    return out


# --- SpoolmanDB ---------------------------------------------------------------------------------------------------

def _parse_spoolman(data):
    """One entry per color and spool size: joined to one record per brand and material with the same print values, the
    colors only to be found by their names ("Matte Ivory White")."""
    groups = {}
    for f in data:
        if not isinstance(f, dict) or not _text(f.get("material")):
            continue
        rec = dict(brand=_text(f.get("manufacturer")), material=_text(f["material"]))
        nz, bed = f.get("extruder_temp_range"), f.get("bed_temp_range")
        _put(rec, density=_num(f.get("density")),
             nozzle=_span(*nz) if isinstance(nz, list) and len(nz) == 2 else _span(f.get("extruder_temp"), None),
             bed=_span(*bed) if isinstance(bed, list) and len(bed) == 2 else _span(f.get("bed_temp"), None))
        key = json.dumps(rec, sort_keys=True)
        g = groups.setdefault(key, (rec, []))
        name = _text(f.get("name"))
        if name and name not in g[1]:
            g[1].append(name)
    return [dict(rec, name=rec["material"], colors=names) for rec, names in groups.values()]


SOURCES = [
    dict(id="open-filament-database", label="Open Filament Database", page="https://openfilamentdatabase.org",
         url="https://api.openfilamentdatabase.org/json/all.json", env="SOMA_OFD_URL", parse=_parse_ofd),
    dict(id="spoolmandb", label="SpoolmanDB", page="https://github.com/Donkie/SpoolmanDB",
         url="https://donkie.github.io/SpoolmanDB/filaments.json", env="SOMA_SPOOLMAN_URL", parse=_parse_spoolman),
]


# --- Cache --------------------------------------------------------------------------------------------------------

def cache_dir():
    """`filament-db/` in the app data: the profile the current folder belongs to when it is a model of the app."""
    from . import bridge
    bridge.near(Path.cwd())
    return bridge.data_dirs()[0] / "filament-db"


def _read(folder, src):
    try:
        c = json.loads((folder / f"{src['id']}.json").read_text(encoding="utf-8"))
        if c["format"] == FORMAT and _num(c["fetched"]) is not None and isinstance(c["records"], list) and c["records"] \
                and all(isinstance(r, dict) and isinstance(r.get("name"), str) for r in c["records"]):
            return c
    except Exception:
        pass
    return None


def _write(file, data):
    """Through a file of its own per process: two agents may look something up at the same time."""
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(f"{file.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8", newline="\n")
        os.replace(tmp, file)
    finally:
        tmp.unlink(missing_ok=True)


def _failures(folder):
    try:
        d = json.loads((folder / "failed.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _note_failure(folder, src, now):
    """Remembers when the source did not answer (now), or that it did (None)."""
    d = _failures(folder)
    if now is None and src["id"] not in d:
        return
    d.pop(src["id"], None)
    if now is not None:
        d[src["id"]] = now
    try:
        _write(folder / "failed.json", d)
    except OSError:
        pass


def _age(c, now):
    # A clock that was set back must not keep a download forever
    return max(0.0, now - c["fetched"]) if c["fetched"] <= now + 3600 else float("inf")


def _download(src):
    import ssl
    import urllib.request
    from . import __version__
    url = os.environ.get(src["env"]) or src["url"]
    ctx = ssl.create_default_context()
    try:
        import certifi  # a standalone Python may not find the system's certificates
        ctx.load_verify_locations(certifi.where())
    except Exception:
        pass
    try:
        req = urllib.request.Request(url, headers={"User-Agent": f"SOMA/{__version__}", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx if url.startswith("https:") else None) as r:
            raw = r.read(MAX_BYTES + 1)
    except Exception as e:
        raise DbError(f"{src['label']} could not be reached ({getattr(e, 'reason', None) or e})") from None
    if len(raw) > MAX_BYTES:
        raise DbError(f"{src['label']} sent more than {MAX_BYTES // 1024 // 1024} MB")
    try:
        records = src["parse"](json.loads(raw.decode("utf-8")))
    except Exception:
        raise DbError(f"{src['label']} sent data SOMA cannot read") from None
    if len(records) < MIN_RECORDS:
        raise DbError(f"{src['label']} sent only {len(records)} filaments, the download was not used")
    return records


def _fetch(folder, src, now):
    try:
        records = _download(src)
    except DbError:
        _note_failure(folder, src, now)
        raise
    c = dict(format=FORMAT, source=src["id"], fetched=now, records=records)
    try:
        _write(folder / f"{src['id']}.json", c)
    except OSError:
        pass  # a cache that cannot be written only costs the next lookup a download
    _note_failure(folder, src, None)
    return c


def _result(src, c, now, notes):
    return dict(source=src["id"], label=src["label"], page=src["page"], fetched=c["fetched"],
                stale=_age(c, now) > TTL, records=c["records"], notes=notes)


def load(folder=None, offline=False, now=None):
    """The filaments of the first source that has them (see the top): dict(source, label, page, fetched, stale, records,
    notes), or None when no source answers and nothing is in the cache; then notes_of_last_load says why."""
    folder = Path(folder) if folder else cache_dir()
    now = time.time() if now is None else now
    notes, failed, cached = [], _failures(folder), {}
    for src in SOURCES:
        c = cached[src["id"]] = _read(folder, src)
        if c and _age(c, now) <= TTL:
            return _result(src, c, now, notes)
        if offline:
            continue
        since = _num(failed.get(src["id"]))
        if since is not None and 0 <= now - since < RETRY:
            notes.append(f"{src['label']} did not answer {max(1, round((now - since) / 60))} min ago, not asked again yet "
                         "(soma filament --update asks now)")
            continue
        try:
            return _result(src, _fetch(folder, src, now), now, notes)
        except DbError as e:
            notes.append(str(e))
    for src in SOURCES:
        c = cached[src["id"]]
        if c:
            days = _age(c, now) / 86400
            notes.append("using the last download" + (f", {days:.0f} days old" if days < 1e5 else ""))
            return _result(src, c, now, notes)
    load.notes = notes or ["no filament database downloaded yet"]
    return None


load.notes = []


def update(folder=None, now=None):
    """Asks every source now. Returns one entry per source: dict(source, label, ok, count, error)."""
    folder = Path(folder) if folder else cache_dir()
    now = time.time() if now is None else now
    out = []
    for src in SOURCES:
        e = dict(source=src["id"], label=src["label"], ok=True)
        try:
            e["count"] = len(_fetch(folder, src, now)["records"])
        except DbError as err:
            e.update(ok=False, error=str(err))
        out.append(e)
    return out


def status(folder=None, now=None):
    """What the cache has: per source dict(source, label, page, fetched, count, stale), fetched None without a download."""
    folder = Path(folder) if folder else cache_dir()
    now = time.time() if now is None else now
    out = []
    for src in SOURCES:
        c = _read(folder, src)
        out.append(dict(source=src["id"], label=src["label"], page=src["page"], fetched=c["fetched"] if c else None,
                        count=len(c["records"]) if c else 0, stale=bool(c) and _age(c, now) > TTL))
    return out


# --- Search ------------------------------------------------------------------------------------------------------

def words(text):
    return re.findall(r"[a-z0-9]+\+?", str(text or "").lower())


def search(records, query, limit=5):
    """(records, number found): those with every word of the query in brand, name, material or colors, the closest
    names first, at most limit of them. A word may
    be the start of a longer one ("prusa" finds Prusament) unless it is short: "pa" is not "paht", "pc" not "pctg"."""
    want = words(query)
    if not want:
        return [], 0
    hits = []
    for i, r in enumerate(records):
        main = words(f"{r.get('brand')} {r['name']} {r.get('material')}")
        colors = [w for c in r.get("colors") or [] if isinstance(c, str) for w in words(c)]
        extra = 0
        for w in want:
            if w in main:
                continue
            if len(w) >= 4 and any(m.startswith(w) for m in main):
                extra += 1
            elif w in colors:
                extra += 2
            else:
                break
        else:
            # Words of the name nobody asked for ("Silk", "CF") put a filament further down
            surplus = len([w for w in set(words(r["name"])) if w not in want])
            hits.append((bool(r.get("discontinued")), extra + surplus, i, r))
    hits.sort(key=lambda h: h[:3])
    return [h[3] for h in hits[:limit]], len(hits)
