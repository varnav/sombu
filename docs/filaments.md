# Filaments: choosing one, and where SOMA's numbers come from

Background for `soma filament`, the `needs` check of the Bambu Studio export and the materials of the strength
calculation. The table is in `python/soma/filament.py`, the databases are in `python/soma/filamentdb.py`.

## Three layers

| Layer | What it knows | Where it comes from |
|---|---|---|
| SOMA's table | Heat, strength along and across the layers, stiffness, sun, shrinkage, by material | Data sheets and articles below, checked in with SOMA |
| Bambu Studio's preset | Temperatures, plates, chamber, drying, flow, nozzle hardness, layer heights | The user's own installation, read at each lookup, never copied |
| Open filament databases | Temperatures, density, drying, some data sheet values, for all brands | Downloaded when a lookup needs them, kept for a week |

## The databases

The [Open Filament Database](https://openfilamentdatabase.org) (MIT, maintained by SimplyPrint) is asked first: it names products and
carries data sheet values with their source. When it cannot be reached,
[SpoolmanDB](https://github.com/Donkie/SpoolmanDB) (MIT) answers instead: temperatures and density only, products told
apart by their colors.

- A download lasts a week. "Update filament data" in the Export menu, or `soma filament --update`, downloads both now.
- When neither answers, the last download is used, however old, and its age is named. Without one, SOMA's table and
  Bambu Studio's preset still answer.
- A database that did not answer is not asked again for an hour. A bad answer never replaces the last download.
- The request carries nothing about the user or the model. The search runs on the computer.
- Both databases are kept by volunteers: for a part that matters, open the data sheet.

## The table

Bambu Lab's data sheets, printed specimens, dried and annealed (PPA-CF and PPS-CF not annealed). HDT: heat deflection
temperature at 0.45 MPa. Strength and E: along / across the layers, MPa.

| Material | HDT °C | Strength | E | Outdoors | Shrinkage % |
|---|---|---|---|---|---|
| PLA (PLA Basic) | 57 | 35 / 31 | 2580 / 2060 | poor | 0.3 to 0.5 |
| PETG (PETG HF) | 69 | 34 / 23 | 1810 / 1540 | fair | 0.2 to 1.0 |
| ABS | 87 | 33 / 28 | 2200 / 1960 | poor | 0.7 to 1.6 |
| ASA | 100 | 37 / 31 | 2450 / 2120 | good | 0.4 to 0.7 |
| PC | 112 | 55 / 34 | 2110 / 1450 | fair | no source |
| TPU (95A HF) | not stated | 27 / 22 | 9.8 / 7.4 | fair | no source |
| Nylon (PolyMide CoPa) | 111 | 78 / 46 | 2700 / 2210 | poor | 0.7 to 3.0 |
| PLA-CF | 55 | 38 / 26 | 2790 / 2160 | poor | no source |
| PETG-CF | 74 | 35 / 29 | 2460 / 1340 | fair | no source |
| ABS-GF | 99 | 36 / 29 | 3160 / 2250 | poor | no source |
| ASA-CF | 110 | 34 / 30 | 4200 / 2290 | good | no source |
| PET-CF | 205 | 74 / 35 | 4730 / 2160 | no source | no source |
| PAHT-CF | 194 | 92 / 47 | 3860 / 2180 | no source | 0.5 to 1.0 |
| PA6-CF | 186 | 102 / 48 | 4430 / 2170 | no source | 0.5 to 1.0 |
| PA6-GF | 182 | 75 / 27 | 2850 / 1950 | no source | 0.5 to 1.0 |
| PPA-CF | 227 | 168 / 57 | 11800 / 4300 | no source | 0.5 to 1.0 |
| PPS-CF | 264 | 87 / 24 | 8230 / 2850 | no source | no source |

How to read it:

- **One product stands for a material.** Another brand's PETG differs, a "PLA+" more so.
- **Dried specimens.** Nylon takes up water from the air and gets softer and weaker with it.
- **Heat:** a loaded part gives way below its HDT already. SOMA keeps 10 °C distance. That margin is SOMA's reading,
  not a measured limit, and PLA creeps under constant load even at room temperature. PC's sheet gives 112 °C at 0.45 MPa
  and 117 °C at 1.8 MPa, which is the wrong way round: the lower one is used.
- **Outdoors:** qualitative statements of shops and magazines, no measurements. The ratings of PETG, PC and TPU differ
  between sources; UV-stabilized grades last longer. ABS-GF, PLA-CF, PETG-CF and ASA-CF are rated like their base plastic.
- **Shrinkage:** ranges for the plastic while it cools (SpecialChem's, as listed by filament2print; nylon: PA12 to
  PA6-6). Fiber-filled nylon has a range of its own. The printed part shrinks differently by shape and infill, so
  measure a test print before scaling a model. Bambu Studio's presets for PLA, ASA, PAHT-CF and TPU compensate nothing (100 %).
- **Food contact** is not in the table: it depends on the product's own statement, the colors, the nozzle and the
  layers, not on the material.

The strength calculation (`soma.fem`) uses these values for the materials it did not have before. PLA, PETG, ABS, ASA
and PA keep their older, rounder values, so that earlier results stay comparable; across the layers those are
lower than the data sheets. "PA printed" is half of PA across the layers, by the same rule.

## Nozzles

`soma filament --nozzles` lists the layer heights Bambu Studio allows for the printer (P2S: 0.04 to 0.14 mm with the
0.2 mm nozzle, 0.08 to 0.28 with 0.4, 0.12 to 0.42 with 0.6, 0.16 to 0.56 with 0.8). Without Bambu Studio a quarter to
70 % of the nozzle; Prusa's upper limit is 80 %. A wall should have at least two lines. Filaments with particles
(fiber, wood, glitter) clog small nozzles, and fiber wears brass ones.

## What the user has

`soma filament --mine` reads two things from Bambu Studio's data folder and changes neither:

- **Own filament presets** in `user/<account>/filament` (the account in `preset_folder` of `BambuStudio.conf`, `default`
  without one), those not based on a preset of Bambu's in `base/`. They hold only what was changed, one value per extruder
  variant with `nil` where the parent's stays. A preset whose parent is gone is left out. In an exported project
  `inherits_group` names the parent and `different_settings_to_system` the changed settings, as Bambu Studio saves it.
- **The AMS**: `ams_filament_ids` in `BambuStudio.conf`, a list of filament ids per printer. No colours, no amounts, no
  date, so it is a hint and not the state of the printer.

The spools in Bambu Studio's Filament Manager are not read: Bambu Studio 2.9 gets them from the user's Bambu account
through its network plugin. The program knows a file `spools.json`, but none was there on the computer this was checked on
(December 2026).

## Not covered

Chemical resistance, friction, flame ratings and long-term creep have no table yet. The
[open material database](https://dau.url.edu/handle/20.500.14342/4760) (tensile tests of 25 materials on 9 printers) and
a [Zenodo data set](https://zenodo.org/records/8089569) of 19 materials could check the strength values against
independent tests; neither is used so far.

## Sources

- Bambu Lab's technical data sheets of PLA Basic, PETG HF, ABS, ASA, PC, TPU 95A HF, PLA-CF, PETG-CF, ABS-GF, ASA-CF, PET-CF,
  PAHT-CF, PA6-CF, PA6-GF, PPA-CF and PPS-CF. `soma filament "Bambu PAHT-CF"` shows the link of each
- Open Filament Database (PolyMide CoPa, ABS-GF, and the same Bambu Lab sheets)
- Shrinkage: [filament2print](https://filament2print.com/en/blog/contrazioni-warping-stampa-3d)
- Outdoors: [All3DP](https://all3dp.com/1/best-3d-printing-materials-for-outdoor-use/),
  [MatterHackers](https://matterhackers.com/articles/the-best-3d-printing-filament-for-outdoor-use),
  [3DJake](https://www.3djake.com/info/ratgeber/outdoor-ready-filaments-for-weather-resistant-3d-prints),
  [QIDI](https://qidi3d.com/blogs/print-lab/asa-vs-petg-filament-direct-sunlight), Bambu Lab's ASA data sheet
- Nozzles: Prusa on [layers](https://help.prusa3d.com/article/layer-height_1748) and
  [nozzle diameters](https://blog.prusa3d.com/everything-about-nozzles-with-a-different-diameter_8344/), Bambu Studio's printer presets
