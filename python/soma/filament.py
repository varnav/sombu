"""Filaments: which one suits a part, what it needs to print, and what a nozzle can do. Used by `soma filament` and by
the Bambu export, which compares what the parts need ("needs" in print-settings.json) with the filament they print in.

Three layers, each named in the output:
- SOMA's own table by material (FAMILIES): heat, strength along and across the layers, sun, shrinkage. Background and
  sources: docs/filaments.md.
- The preset in the user's Bambu Studio (temperatures, plates, drying, flow), Bambu's or one the user made, and the
  filaments last seen in the AMS: read when asked, never copied or changed.
- Open filament databases for every other brand (filamentdb.py), kept for a week.
"""
import re

# Per material. hdt: heat deflection temperature at 0.45 MPa in °C, E: Young's modulus and strength: tensile strength in
# MPa, each along the layers and across them, density in g/cm³: Bambu Lab's data sheets, printed specimens, dried and
# annealed (PPA-CF and PPS-CF not annealed). The preset's numbers are for one product; another brand's differ.
# outdoor: "good", "fair" (sheltered or for a season) or "poor" in sun and weather, None where there is no source. shrink: % of the size while cooling
# (SpecialChem's ranges as listed by filament2print), None where there is no source. abrasive: wears a brass nozzle.
FAMILIES = {
    "pla": dict(label="PLA", hdt=57, E=(2580, 2060), strength=(35, 31), density=1.24, outdoor="poor", shrink=(0.3, 0.5),
                use="stiff, accurate, easy to print; creeps under constant load and goes soft in a hot car"),
    "petg": dict(label="PETG", hdt=69, E=(1810, 1540), strength=(34, 23), density=1.28, outdoor="fair", shrink=(0.2, 1.0),
                 use="tougher than PLA, takes moisture and some warmth; strings, sticks hard to smooth plates"),
    "abs": dict(label="ABS", hdt=87, E=(2200, 1960), strength=(33, 28), density=1.05, outdoor="poor", shrink=(0.7, 1.6),
                enclosure=True, use="tough and heat resistant indoors; warps, fumes. ASA does the same and lasts outdoors"),
    "asa": dict(label="ASA", hdt=100, E=(2450, 2120), strength=(37, 31), density=1.05, outdoor="good", shrink=(0.4, 0.7),
                enclosure=True, use="the choice for outdoors and heat; warps, fumes"),
    "pc": dict(label="PC", hdt=112, E=(2110, 1450), strength=(55, 34), density=1.20, outdoor="fair", shrink=None,
               enclosure=True, use="strong, tough and heat resistant; warps, must be dry"),
    "tpu": dict(label="TPU", hdt=None, E=(9.8, 7.4), strength=(27, 22), density=1.22, outdoor="fair", shrink=None,
                flexible=True, use="rubber-like: grips, seals, bumpers; prints slowly, must be dry"),
    "pa": dict(label="nylon", hdt=111, E=(2700, 2210), strength=(78, 46), density=1.12, outdoor="poor", shrink=(0.7, 3.0),
               enclosure=True, use="tough, wears well against other materials; softer and weaker once it has taken up "
                                   "moisture, warps, must be dry"),
    "pla-cf": dict(label="PLA-CF", hdt=55, E=(2790, 2160), strength=(38, 26), density=1.22, outdoor="poor", shrink=None,
                   abrasive=True, use="PLA with a matte look, stiffer in bending; no more heat resistance than PLA"),
    "petg-cf": dict(label="PETG-CF", hdt=74, E=(2460, 1340), strength=(35, 29), density=1.25, outdoor="fair", shrink=None,
                    abrasive=True, use="PETG, stiffer and matte"),
    "abs-gf": dict(label="ABS-GF", hdt=99, E=(3160, 2250), strength=(36, 29), density=1.08, outdoor="poor", shrink=None,
                   abrasive=True, enclosure=True, use="ABS, stiffer, warps less"),
    "asa-cf": dict(label="ASA-CF", hdt=110, E=(4200, 2290), strength=(34, 30), density=1.02, outdoor="good", shrink=None,
                   abrasive=True, enclosure=True, use="stiff parts for outdoors and heat"),
    "pet-cf": dict(label="PET-CF", hdt=205, E=(4730, 2160), strength=(74, 35), density=1.29, outdoor=None, shrink=None,
                   abrasive=True, enclosure=True, use="stiff, strong, takes up little water; needs drying and annealing for "
                                                      "its heat resistance"),
    "paht-cf": dict(label="PAHT-CF", hdt=194, E=(3860, 2180), strength=(92, 47), density=1.06, outdoor=None,
                    shrink=(0.5, 1.0), abrasive=True, enclosure=True,
                    use="stiff, strong and heat resistant, less thirsty than PA6; binds on itself where parts move"),
    "pa6-cf": dict(label="PA6-CF", hdt=186, E=(4430, 2170), strength=(102, 48), density=1.09, outdoor=None,
                   shrink=(0.5, 1.0), abrasive=True, enclosure=True,
                   use="stiff and strong when dry, loses a good part of it once moist; binds on itself where parts move"),
    "pa6-gf": dict(label="PA6-GF", hdt=182, E=(2850, 1950), strength=(75, 27), density=1.14, outdoor=None,
                   shrink=(0.5, 1.0), abrasive=True, enclosure=True,
                   use="like PA6-CF, less stiff and weaker across the layers, cheaper"),
    "ppa-cf": dict(label="PPA-CF", hdt=227, E=(11800, 4300), strength=(168, 57), density=1.25, outdoor=None,
                   shrink=(0.5, 1.0), abrasive=True, enclosure=True,
                   use="the stiffest and strongest along the layers; expensive, brittle, must be dry"),
    "pps-cf": dict(label="PPS-CF", hdt=264, E=(8230, 2850), strength=(87, 24), density=1.26, outdoor=None, shrink=None,
                   abrasive=True, enclosure=True, use="the most heat, chemicals, flame retardant; brittle, weak across the layers"),
}
# Order of the suggestions: cheap and easy to print first
EASE = ["pla", "petg", "tpu", "pla-cf", "petg-cf", "asa", "abs", "asa-cf", "abs-gf", "pc", "pa", "pet-cf", "paht-cf", "pa6-cf",
        "pa6-gf", "ppa-cf", "pps-cf"]
# A part gives way under load below its HDT already: this much distance in °C between the heat a part sees and the HDT.
# SOMA's reading, not a measured limit
HEAT_MARGIN = 10.0
OUTDOOR = {"good": 3, "fair": 2, None: 1, "poor": 0}
FOOD_NOTE = ("Food contact: no filament is safe by its name alone. The layers hold dirt, pigments and a brass nozzle add "
             "their own, so follow the maker's statement and keep it to dry or short contact, or seal the part.")
NEEDS = ("heat", "outdoor", "flexible")

_FIBER = re.compile(r"(PAHT|PPA|PA6|PA66|PA12|PA|NYLON|PLA|PETG|PET|ABS|ASA|PPS)-(CF|GF)")
_FIBER_FAMILY = {"PLA": "pla-cf", "PETG": "petg-cf", "PET": "pet-cf", "ABS": "abs-gf", "ASA": "asa-cf", "PPS": "pps-cf",
                 "PPA": "ppa-cf", "PAHT": "paht-cf", "PA12": "paht-cf"}
_PLAIN = {"PLA": "pla", "PLA+": "pla", "PETG": "petg", "PCTG": "petg", "ABS": "abs", "ASA": "asa", "PC": "pc", "TPU": "tpu",
          "TPE": "tpu", "PA": "pa", "PA6": "pa", "PA66": "pa", "PA12": "pa", "NYLON": "pa"}


def family(name):
    """The key in FAMILIES for a filament's name or type ("Bambu PAHT-CF @BBL P2S", "PETG HF", "Nylon"), or None. A
    support material ("Support for PLA") is none of them."""
    text = re.sub(r"\s*@.*$", "", str(name or "")).upper()
    if re.search(r"\b(SUPPORT|AERO|PVA|BVOH)\b", text):
        return None
    toks = [t.strip("-") for t in re.split(r"[\s_/()]+", text) if t.strip("-")]
    for i, t in enumerate(toks):
        # "PAHT CF" is written both ways
        m = _FIBER.fullmatch(t) or (_FIBER.fullmatch(f"{t}-{toks[i + 1]}") if i + 1 < len(toks) else None)
        if m:
            base, fiber = m.groups()
            if base in _FIBER_FAMILY:
                return _FIBER_FAMILY[base]
            return "pa6-gf" if fiber == "GF" else "pa6-cf"
    return next((_PLAIN[t] for t in toks if t in _PLAIN), None)


def heat_limit(fam):
    """The warmest a loaded part should get in this material, °C, or None where nobody states an HDT (TPU)."""
    h = FAMILIES[fam]["hdt"]
    return None if h is None else h - HEAT_MARGIN


def suggest(heat=None, outdoor=False, flexible=False, stiff=False, strong=False):
    """Materials for what a part needs: a list of (key, remarks), the easiest to print first, or the stiffest or strongest
    across the layers first when that is asked for."""
    out = []
    for k in EASE:
        f, remarks = FAMILIES[k], []
        if flexible != bool(f.get("flexible")):
            continue
        if heat is not None:
            lim = heat_limit(k)
            if lim is None:
                remarks.append("no heat deflection temperature stated, check the data sheet")
            elif heat > lim:
                continue
        if outdoor:
            if f["outdoor"] == "poor":
                continue
            if f["outdoor"] == "fair":
                remarks.append("outdoors only sheltered, for a season, or in a UV-stabilized grade")
            if f["outdoor"] is None:
                remarks.append("no source for sun and weather, check the data sheet")
        if f.get("enclosure"):
            remarks.append("needs an enclosed printer")
        if f.get("abrasive"):
            remarks.append("needs a hardened nozzle")
        out.append((k, remarks))
    if outdoor:
        out.sort(key=lambda x: -OUTDOOR[FAMILIES[x[0]]["outdoor"]])
    if stiff:
        out.sort(key=lambda x: -FAMILIES[x[0]]["E"][0])
    if strong:
        out.sort(key=lambda x: -FAMILIES[x[0]]["strength"][1])
    return out


# --- "needs" in print-settings.json, for the export ----------------------------------------------------------------

def needs_error(needs):
    """What is wrong with a "needs" object, or None."""
    if not isinstance(needs, dict):
        return "\"needs\" must be an object, e.g. {\"heat\": 80, \"outdoor\": true}"
    bad = sorted(set(needs) - set(NEEDS))
    if bad:
        return f"\"needs\": unknown {', '.join(bad)}. Known: {', '.join(NEEDS)}"
    h = needs.get("heat")
    if h is not None and (isinstance(h, bool) or not isinstance(h, (int, float)) or not -50 <= h <= 400):
        return "\"needs\": \"heat\" is the temperature the part gets to in °C, a number from -50 to 400"
    for k in ("outdoor", "flexible"):
        if k in needs and not isinstance(needs[k], bool):
            return f"\"needs\": \"{k}\" is true or false"
    return None


def problems(needs, filament):
    """What the filament does not give a part that needs this: a list of texts."""
    fam = family(filament)
    if not needs or fam is None:
        return []
    f, out = FAMILIES[fam], []
    heat = needs.get("heat")

    def instead():
        s = [FAMILIES[k]["label"] for k, _ in suggest(heat, bool(needs.get("outdoor")), bool(needs.get("flexible")))
             if k != fam][:3]
        return f" Suitable: {', '.join(s)}." if s else ""
    if heat is not None:
        if f["hdt"] is None:
            if heat > 50:
                out.append(f"no heat deflection temperature is stated for {f['label']}, but the part gets to {heat:g} °C: "
                           "check the data sheet")
        elif heat > heat_limit(fam):
            how = "gives way at" if heat > f["hdt"] else "comes close to its limit at"
            out.append(f"{f['label']} {how} {heat:g} °C (heat deflection {f['hdt']} °C).{instead()}")
    if needs.get("outdoor") and f["outdoor"] == "poor":
        out.append(f"{f['label']} does not last in sun and weather.{instead()}")
    if needs.get("flexible") and not f.get("flexible"):
        out.append(f"{f['label']} is not flexible: use TPU")
    return out


def check(parts):
    """Warnings for the Bambu export: parts is a list of (name, needs, filament). Parts with the same problem share one."""
    seen = {}
    for name, needs, fil in parts:
        for text in problems(needs, fil):
            seen.setdefault(text, []).append(name)
    total = len(parts)
    return [f"filament of {'all parts' if total > 1 and len(n) == total else ', '.join(n[:4]) + (f' and {len(n) - 4} more' if len(n) > 4 else '')}: {t}"
            for t, n in seen.items()]


# --- Bambu Studio's preset ---------------------------------------------------------------------------------------

def _first(v):
    v = v[0] if isinstance(v, list) and v else v
    s = str(v if v is not None and v != [] else "").strip()
    return s if s and s.lower() != "nil" else None


def _number(v):
    try:
        return float(str(_first(v)).rstrip("%"))
    except ValueError:
        return None


def preset(query, printer=None):
    """What the user's Bambu Studio has for this filament and printer: dict(name, printer, ...) or None."""
    from . import bambu
    prof = bambu.Profiles()
    if not prof.available:
        return None
    printer = printer or bambu._studio_conf().get("machine") or bambu.DEFAULT_PRINTER
    machine = prof.load("machine", printer)
    if machine is None:
        return None
    # Only a material ("PLA"): Bambu Studio's generic preset, not whichever name is shortest
    bare = len(str(query).split()) == 1
    names = [f"Generic {query}", query] if bare else [query]
    have = next((h for h in (bambu.filament_nozzles(prof, n, printer) for n in names) if h), None)
    if not have:
        return None
    nz = bambu._nozzle_suffix(printer)
    name = have.get(nz) or next(iter(have.values()))
    d = prof.load("filament", name) or {}
    plates = {}
    for plate, key in bambu._PLATE_TEMP.items():
        t = _number(d.get(key))
        if t:
            plates[plate] = t
    out = dict(name=name, printer=printer, nozzles=list(have), type=_first(d.get("filament_type")),
               nozzle_temperature=_number(d.get("nozzle_temperature")),
               range=[_number(d.get("nozzle_temperature_range_low")), _number(d.get("nozzle_temperature_range_high"))],
               plates=plates, chamber=_number(d.get("chamber_temperatures")), softens=_number(d.get("temperature_vitrification")),
               flow=_number(d.get("filament_max_volumetric_speed")), hardness=_number(d.get("required_nozzle_HRC")),
               density=_number(d.get("filament_density")), price=_number(d.get("filament_cost")))
    if prof.is_own("filament", name):
        out["own"] = own_info(prof, name)
    # The user's own presets of this filament: found by the preset they are based on, whatever the user called them
    plain = lambda n: re.sub(r"\s*@.*$", "", n or "")
    out["own_presets"] = [i for i in (own_info(prof, n) for n in prof.own_filaments() if n != name and bambu._fits(prof, n, printer))
                          if i["based_on"] and plain(i["based_on"]) == plain(name)]
    temps = [n for n in (_number([t]) for t in d.get("filament_dev_ams_drying_temperature") or []) if n]
    hours = [n for n in (_number([t]) for t in d.get("filament_dev_ams_drying_time") or []) if n]
    if temps:
        out["drying"] = [min(temps), max(temps)]
        if hours:
            out["drying_hours"] = [min(hours), max(hours)]
    return out


def own_info(prof, name):
    """A filament preset the user made: dict(name, based_on, changes {setting: [theirs, own]})."""
    parent, diff = prof.own_changes(name)
    show = lambda v: "/".join(dict.fromkeys(str(x) for x in (v if isinstance(v, list) else [v]))) if v not in (None, []) else "not set"

    def pair(a, b):
        # One value per extruder variant: only those that differ
        if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            a, b = [x for x, y in zip(a, b) if x != y], [y for x, y in zip(a, b) if x != y]
        return [show(a), show(b)]
    return dict(name=name, based_on=parent or None, changes={k: pair(a, b) for k, (a, b) in diff.items()})


def own_line(info, most=5):
    """"Bambu PLA Silk @BBL P2S - Improved": nozzle_temperature 235 instead of 230"""
    if not info["based_on"]:
        return f"\"{info['name']}\": not based on a preset of Bambu's"
    ch = [f"{k} {b if len(b) <= 40 else 'changed'}" + (f" instead of {a}" if len(b) <= 40 and len(a) <= 40 else "") for k, (a, b) in info["changes"].items()]
    more = f" and {len(ch) - most} more" if len(ch) > most else ""
    return f"\"{info['name']}\": " + (", ".join(ch[:most]) + more if ch else f"same values as {info['based_on']}")


AMS_NOTE = "as Bambu Studio last saved it, may be out of date; colours and amounts are not known"


def ams():
    """The filaments in the AMS (bambu.ams_filaments), each with the key of its material, or None."""
    from . import bambu
    prof = bambu.Profiles()
    have = bambu.ams_filaments(prof) if prof.available else None
    return [dict(a, material=family(a["name"]) or family(a["type"])) for a in have] if have else None


def ams_name(a):
    return a["name"] or f"unknown filament {a['id']}"


def ams_fit(have, keys):
    """One line: which filaments in the AMS are of these materials."""
    fit = list(dict.fromkeys(ams_name(a) for a in have if a["material"] in keys))
    if fit:
        return f"In the AMS ({AMS_NOTE}), of these materials: {', '.join(fit)}"
    return f"In the AMS ({AMS_NOTE}): none of these materials, only {', '.join(dict.fromkeys(ams_name(a) for a in have))}"


def nozzles(printer=None):
    """What each nozzle can do: dict(nozzle, layer, line, wall, source). The layer heights from the user's Bambu Studio for
    the printer, otherwise a quarter to 70 % of the nozzle. line and wall: one line, and the two a wall should have."""
    from . import bambu
    prof = bambu.Profiles()
    printer = printer or (bambu._studio_conf().get("machine") if prof.available else None) or bambu.DEFAULT_PRINTER
    out = []
    for nz in bambu.NOZZLES:
        d = float(nz)
        m = prof.load("machine", bambu.with_nozzle(printer, nz)) if prof.available else None
        lo, hi = _number((m or {}).get("min_layer_height")), _number((m or {}).get("max_layer_height"))
        own = bool(lo and hi)
        line = round(d + 0.02, 2)  # Bambu's outer wall line: 0.22, 0.42, 0.62, 0.82 mm
        out.append(dict(nozzle=d, layer=[lo, hi] if own else [round(d / 4, 2), round(d * 0.7, 2)], line=line,
                        wall=round(2 * line, 2), source=f"Bambu Studio, {bambu.with_nozzle(printer, nz)}" if own else "rule of thumb"))
    return out


NOZZLE_USE = {0.2: "fine text and detail; much longer prints, clogs with fiber, wood, glitter and glow filaments",
              0.4: "the default", 0.6: "strong and large parts, fiber-filled filaments; less detail, supports come off harder",
              0.8: "big, coarse parts, fast; visible layers, no fine detail"}


# --- Text for `soma filament` --------------------------------------------------------------------------------------

def _range(v, unit):
    if not v or all(x is None for x in v):
        return None
    lo, hi = v[0] if v[0] is not None else v[1], v[1] if v[1] is not None else v[0]
    return f"{lo:g} {unit}" if lo == hi else f"{lo:g} to {hi:g} {unit}"


def short_line(fam):
    """One line for the list of suggestions."""
    f = FAMILIES[fam]
    heat = f"heat up to {heat_limit(fam):g} °C" if f["hdt"] is not None else "heat not stated"
    return (f"{f['label']}: {heat}; {f['strength'][0]} / {f['strength'][1]} MPa along / across the layers; E {f['E'][0]:g} MPa; "
            f"{f['use']}")


def family_lines(fam):
    f = FAMILIES[fam]
    lines = [f"{f['label']}: {f['use']}"]
    if f["hdt"] is None:
        lines.append("  heat: no heat deflection temperature stated")
    else:
        lines.append(f"  heat: gives way at about {f['hdt']} °C (HDT at 0.45 MPa), keep loaded parts below {heat_limit(fam):g} °C")
    lines.append(f"  strength: {f['strength'][0]} MPa along the layers, {f['strength'][1]} across; stiffness (E) {f['E'][0]:g} / {f['E'][1]:g} MPa; "
                 f"density {f['density']:g} g/cm³")
    lines.append(f"  outdoors: {f['outdoor'] or 'no source, check the data sheet'}")
    lines.append("  shrinkage: " + (f"{f['shrink'][0]:g} to {f['shrink'][1]:g} % while cooling (on 100 mm: {f['shrink'][0]:g} to "
                                      f"{f['shrink'][1]:g} mm)" if f["shrink"] else "no figure with a source, measure a test print"))
    need = [t for k, t in (("enclosure", "an enclosed printer"), ("abrasive", "a hardened nozzle")) if f.get(k)]
    if need:
        lines.append(f"  needs: {', '.join(need)}")
    return lines


def preset_lines(p):
    from . import bambu
    lines = [f"Bambu Studio preset: {p['name']} ({p['printer']})"]
    if p.get("own"):
        lines.append(f"  made by the user, {own_line(p['own'])}")
    t = _range(p["range"], "°C")
    if p["nozzle_temperature"]:
        lines.append(f"  nozzle: {p['nozzle_temperature']:g} °C" + (f" (range {t})" if t else ""))
    if p["plates"]:
        lines.append("  plate: " + ", ".join(f"{k} {v:g} °C" for k, v in p["plates"].items()))
    if p["chamber"]:
        lines.append(f"  chamber: {p['chamber']:g} °C")
    if p["softens"]:
        lines.append(f"  softening temperature (Bambu Studio's setting, not a load limit): {p['softens']:g} °C")
    if p.get("drying"):
        lines.append(f"  drying in the AMS: {_range(p['drying'], '°C')}" + (f", {_range(p['drying_hours'], 'h')}" if p.get("drying_hours") else ""))
    if p["flow"]:
        lines.append(f"  flow: at most {p['flow']:g} mm³/s")
    if p["hardness"] and p["hardness"] >= 40:
        lines.append(f"  nozzle material: hardened steel (hardness {p['hardness']:g} HRC or more)")
    lines.append(f"  nozzles with a preset: {', '.join(p['nozzles'])} mm")
    if p.get("own_presets"):
        lines.append("  the user's own presets of this filament (use one by its full name):")
        lines += [f"    {own_line(i)}" for i in p["own_presets"]]
    return lines


def record_lines(r):
    head = r["name"] if r["name"].lower().startswith(str(r.get("brand") or "").lower()) else f"{r.get('brand')} {r['name']}"
    bits = [f"nozzle {_range(r['nozzle'], '°C')}" if r.get("nozzle") else None, f"bed {_range(r['bed'], '°C')}" if r.get("bed") else None,
            f"chamber {_range(r['chamber'], '°C')}" if r.get("chamber") else None,
            f"dry at {_range(r['dry'], '°C')}" + (f" for {r['dry_time']:g} h" if r.get("dry_time") else "") if r.get("dry") else None,
            f"density {r['density']:g} g/cm³" if r.get("density") else None, f"flow {r['flow']:g} mm³/s" if r.get("flow") else None]
    # SpoolmanDB has no product names, only colors: they tell its entries apart
    some = [c for c in r.get("colors") or [] if isinstance(c, str)]
    lines = [f"  {head.strip()}" + (f", e.g. {', '.join(some[:3])}" if some else "") + (f" ({r['material']})" if r.get("material") and r["material"].lower() not in r["name"].lower() else "")
             + (" [discontinued]" if r.get("discontinued") else "")]
    if any(bits):
        lines.append("    " + "; ".join(b for b in bits if b))
    mech = []
    for key, text, unit in (("strength", "tensile strength", "MPa"), ("modulus", "E", "MPa")):
        xy, z, any_ = r.get(f"{key}_xy"), r.get(f"{key}_z"), r.get(key)
        if xy or z:
            mech.append(f"{text} " + " / ".join(f"{v:g} {d}" for v, d in ((xy, "along"), (z, "across")) if v) + f" {unit}")
        elif any_:
            mech.append(f"{text} {any_:g} {unit} (direction not stated)")
    if r.get("hdt"):
        mech.append(f"HDT {r['hdt']:g} °C")
    if mech:
        lines.append("    data sheet: " + "; ".join(mech))
    if r.get("sheet"):
        lines.append(f"    {r['sheet']}")
    return lines
