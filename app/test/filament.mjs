// Test of `soma filament` and the entry "Update filament data" in the Export menu. A local server plays the two open
// filament databases (SOMA_OFD_URL, SOMA_SPOOLMAN_URL): the first one is asked, the second when it does not answer, a
// download lasts a week, an old one is better than none, a bad answer never replaces the cache. Then what a part needs
// ("needs" in print-settings.json, checked by the Bambu export), the suggestions, the materials for the strength
// calculation, what the user has in Bambu Studio (own filament presets, the AMS as last saved; a made-up data folder,
// SOMA_BAMBU_DATA), and the menu entry in the app. Call: npm run test:filament (builds first).
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { APP, checker, cleanup, sleep, startApp } from './harness.mjs';

const t = checker();
const { check } = t;
const PY = process.env.SOMA_PYTHON || path.join(process.env.LOCALAPPDATA ?? '', 'soma-dev', 'venv', 'Scripts', 'python.exe');
const work = fs.mkdtempSync(path.join(os.tmpdir(), 'soma-filament-'));
const cache = path.join(work, 'ud', 'filament-db');
const OFD = path.join(cache, 'open-filament-database.json');
const SPOOL = path.join(cache, 'spoolmandb.json');

// ---- The two databases ------------------------------------------------------------------------------------------------
const filler = Array.from({ length: 30 }, (_, i) => i);
const ofd = {
  brands: [{ id: 'b1', name: 'Acme' }],
  filaments: [
    { name: 'Rocket PETG', brand_id: 'b1', material: 'PETG', density: 1.27, min_print_temperature: 231, max_print_temperature: 252, min_bed_temperature: 70,
      max_bed_temperature: 80, dry_temperature: 65, dry_time: 6, data_sheet_url: 'https://example.com/rocket.pdf',
      mechanical: [{ property: 'tensile_strength', direction: 'XY', value: 41, unit: 'MPa' }, { property: 'tensile_strength', direction: 'Z', value: 3000, unit: 'psi' },
        { property: 'heat_deflection_045', direction: 'unknown', value: 71, unit: '°C' }] },
    { name: 'Rocket PETG Silk', brand_id: 'b1', material: 'PETG', density: 1.27, data_sheet_url: 'javascript:alert(1)' },
    'not a filament',
    ...filler.map((i) => ({ name: `Filler ${i}`, brand_id: 'b1', material: 'PLA', density: 1.24 })),
  ],
};
const spool = [
  { manufacturer: 'Acme', name: 'Moon Gray', material: 'PETG', density: 1.27, extruder_temp: 240, bed_temp: 75 },
  { manufacturer: 'Acme', name: 'Mars Red', material: 'PETG', density: 1.27, extruder_temp: 240, bed_temp: 75 },
  ...filler.map((i) => ({ manufacturer: `Maker ${i}`, name: 'Black', material: 'PLA', density: 1.24, extruder_temp: 210 })),
];
const answers = { '/ofd': { status: 200, body: ofd }, '/spool': { status: 200, body: spool } };
const asked = { '/ofd': 0, '/spool': 0 };
const srv = http.createServer((req, res) => {
  asked[req.url]++;
  const a = answers[req.url];
  res.writeHead(a.status, { 'Content-Type': 'application/json' });
  res.end(typeof a.body === 'string' ? a.body : JSON.stringify(a.body));
});
await new Promise((r) => srv.listen(0, '127.0.0.1', r));
const base = `http://127.0.0.1:${srv.address().port}`;
const DB_ENV = { SOMA_OFD_URL: `${base}/ofd`, SOMA_SPOOLMAN_URL: `${base}/spool` };
const ENV = { ...process.env, ...DB_ENV, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', SOMA_USER_DATA: path.join(work, 'ud'), NO_PROXY: '127.0.0.1' };

// Not spawnSync: the server above runs in this process and has to answer meanwhile
const run = (args, cwd = work) => new Promise((resolve) => {
  const c = spawn(PY, args, { env: ENV, cwd, windowsHide: true });
  let out = '', err = '';
  c.stdout.on('data', (d) => { out += d; });
  c.stderr.on('data', (d) => { err += d; });
  c.on('error', (e) => resolve({ code: -1, out, err: e.message }));
  c.on('close', (code) => resolve({ code, out, err }));
});
const soma = (...args) => run(['-m', 'soma', 'filament', ...args]);
const age = (file, days) => { const c = JSON.parse(fs.readFileSync(file, 'utf8')); c.fetched -= days * 86400; fs.writeFileSync(file, JSON.stringify(c)); };
const fresh = () => { fs.rmSync(cache, { recursive: true, force: true }); asked['/ofd'] = asked['/spool'] = 0; };
const DOWN = { status: 503, body: 'down' };

let app = null;
try {
  // ---- 1) Lookup and cache --------------------------------------------------------------------------------------------
  let r = await soma('Acme', 'Rocket PETG');
  check('A lookup downloads the first database only', asked['/ofd'] === 1 && asked['/spool'] === 0, JSON.stringify(asked));
  check('It shows temperatures, drying and data sheet values (psi converted)', r.code === 0 && r.out.includes('Acme Rocket PETG') && r.out.includes('nozzle 231 to 252 °C')
    && r.out.includes('dry at 65 °C for 6 h') && r.out.includes('41 along / 20.7 across MPa') && r.out.includes('HDT 71 °C'), r.out + r.err);
  check('The closest name comes first, a link that is not https is dropped', r.out.indexOf('Acme Rocket PETG\n') < r.out.indexOf('Rocket PETG Silk') && !r.out.includes('javascript:'), r.out);
  check('SOMA\'s own table comes with it', r.out.includes('heat deflection') === false && r.out.includes('gives way at about 69 °C'), r.out);
  await soma('Acme Rocket PETG');
  age(OFD, 6);
  await soma('Acme Rocket PETG');
  check('Six days later the cache still answers', asked['/ofd'] === 1, JSON.stringify(asked));
  age(OFD, 2);
  await soma('Acme Rocket PETG');
  check('After a week it is downloaded again', asked['/ofd'] === 2, JSON.stringify(asked));

  // ---- 2) One is the fallback of the other -----------------------------------------------------------------------------
  fresh();
  answers['/ofd'] = DOWN;
  r = await soma('Acme PETG');
  check('The first database is down: the second one answers, with a note', r.code === 0 && r.out.includes('SpoolmanDB') && r.out.includes('Moon Gray, Mars Red')
    && r.out.includes('nozzle 240 °C') && /note: Open Filament Database could not be reached/.test(r.err), r.out + r.err);
  await soma('Acme PETG');
  check('A database that is down is not asked again right away', asked['/ofd'] === 1 && asked['/spool'] === 1, JSON.stringify(asked));
  answers['/spool'] = DOWN;
  age(SPOOL, 30);
  r = await soma('Acme PETG');
  check('Both down: the old download is used and its age named', r.code === 0 && r.out.includes('nozzle 240 °C') && r.err.includes('30 days old'), r.out + r.err);
  fresh();
  r = await soma('PETG');
  check('Both down, nothing downloaded: SOMA\'s table still answers', r.code === 0 && r.out.includes('gives way at about 69 °C') && r.err.includes('could not be reached'), r.out + r.err);

  // ---- 3) Updating by hand ---------------------------------------------------------------------------------------------
  answers['/ofd'] = { status: 200, body: ofd };
  answers['/spool'] = { status: 200, body: spool };
  asked['/ofd'] = asked['/spool'] = 0;
  r = await soma('--update');
  check('--update asks both, also one that was just down', r.code === 0 && asked['/ofd'] === 1 && asked['/spool'] === 1 && fs.existsSync(OFD) && fs.existsSync(SPOOL), r.out + r.err);
  const before = fs.readFileSync(OFD, 'utf8');
  for (const [what, a] of [['an HTML page', { status: 200, body: '<html>' }], ['an empty list', { status: 200, body: { brands: [], filaments: [] } }], ['an error', DOWN]]) {
    answers['/ofd'] = a;
    r = await soma('--update');
    check(`--update with ${what} from one keeps its last download`, r.code === 0 && fs.readFileSync(OFD, 'utf8') === before && r.err.includes('Open Filament Database'), r.out + r.err);
  }
  answers['/spool'] = DOWN;
  r = await soma('--update', '--json');
  check('--update fails when neither answers', r.code === 1 && JSON.parse(r.out).status === 'error' && JSON.parse(r.out).databases[0].count === 32, r.out + r.err);
  fs.writeFileSync(OFD, '{"broken');
  r = await soma('PETG', '--offline');
  check('A damaged cache file does no harm', r.code === 0 && r.out.includes('gives way at'), r.out + r.err);
  answers['/ofd'] = { status: 200, body: ofd };
  answers['/spool'] = { status: 200, body: spool };

  // ---- 4) Suggestions, nozzles, materials ------------------------------------------------------------------------------
  r = await soma('--heat', '80', '--outdoor');
  check('80 °C outdoors: ASA first, no PLA, PETG or ABS', r.out.startsWith('ASA:') && !/^(PLA|PETG|ABS):/m.test(r.out), r.out);
  r = await soma('--flexible');
  check('Flexible: TPU', r.out.startsWith('TPU:') && !r.out.includes('PLA:'), r.out);
  r = await soma('--heat', '390');
  check('Nothing takes 390 °C: said so', r.code === 1 && r.err.includes('No material'), r.out + r.err);
  r = await soma('--nozzles', '--json');
  const nz = JSON.parse(r.out);
  check('Nozzles: layer heights and walls grow with the nozzle', nz.length === 4 && nz.every((n, i) => n.layer[0] < n.layer[1] && (!i || (n.wall > nz[i - 1].wall && n.layer[1] > nz[i - 1].layer[1]))), r.out);
  r = await run(['-c', `
from soma import filament as f, fem
names = {"Bambu PAHT-CF @BBL P2S": "paht-cf", "PETG HF": "petg", "PLA+": "pla", "LUVOCOM 3F PAHT CF 9742": "paht-cf", "PA6-GF": "pa6-gf", "Nylon": "pa",
         "Support for PLA": None, "Something": None, "Bambu TPU 95A HF": "tpu", "PC FR": "pc", "ASA-CF": "asa-cf"}
print([n for n, k in names.items() if f.family(n) != k])
a, b = fem.material("PAHT-CF"), fem.material("PAHT-CF", across_layers=False)
print(a["strength"], a["E"], b["strength"], b["E"], fem.material("PLA")["E"], fem.material("nylon")["strength"], fem.material("PA printed")["strength"])
print([k for k in ("PC", "TPU", "PLA-CF", "PETG-CF", "PET-CF", "PA6-CF", "PA6-GF", "PPA-CF", "PPS-CF", "ASA-CF", "ABS-GF") if fem.material(k)["strength"] <= 0])`]);
  check('Materials are recognized by product names', r.out.split('\n')[0].trim() === '[]', r.out + r.err);
  check('Strength calculation: fiber materials across and along the layers, PLA and nylon as before', r.out.includes('47.0 2180.0 92.0 3860.0 3500.0 50.0 25.0'), r.out + r.err);

  // ---- 5) "needs" in print-settings.json ---------------------------------------------------------------------------------
  const dir = path.join(work, 'model');
  fs.mkdirSync(dir);
  fs.writeFileSync(path.join(dir, 'model.py'), 'import cadquery as cq\nfrom soma import add_part\nadd_part("Duct", cq.Workplane("XY").box(20, 20, 10))\nadd_part("Clip", cq.Workplane("XY").box(20, 20, 10).translate((40, 0, 0)))\n');
  const exportWith = async (settings) => {
    fs.writeFileSync(path.join(dir, 'print-settings.json'), JSON.stringify(settings));
    const e = await run(['-m', 'soma', 'export', '--all', '--format', '3mf', '--bambu', '--plate', '--project', dir, '--out', path.join(dir, 'out.3mf')], dir);
    return { ...e, log: e.out + e.err };
  };
  r = await exportWith({ printer: 'Bambu Lab P2S 0.4 nozzle', filament: 'PLA Basic', objects: { Duct: { needs: { heat: 80 } } } });
  check('Export: PLA for a part that gets 80 °C is named, the other part is not', r.code === 0 && /filament of Duct: PLA gives way at 80 °C.*Suitable: /.test(r.log) && !/filament of .*Clip/.test(r.log), r.log);
  check('"needs" does not end up in the Bambu Studio file', !/known Bambu Studio setting/.test(r.log), r.log);
  r = await exportWith({ printer: 'Bambu Lab P2S 0.4 nozzle', filament: 'PLA Basic', needs: { outdoor: true } });
  check('Export: for all parts at once, one line', (r.log.match(/filament of all parts: PLA does not last/g) ?? []).length === 1, r.log);
  r = await exportWith({ printer: 'Bambu Lab P2S 0.4 nozzle', filament: 'ASA', needs: { heat: 80, outdoor: true } });
  check('Export: a filament that fits gets no line', r.code === 0 && !/filament of /.test(r.log), r.log);
  r = await exportWith({ filament: 'PLA Basic', objects: { Duct: { needs: { heat: 'hot' } } } });
  check('Export: a wrong "needs" is explained', r.code !== 0 && r.log.includes('Duct: "needs": "heat"') && !r.log.includes('Traceback'), r.log);

  // ---- 6) Own presets and the AMS ------------------------------------------------------------------------------------------
  // Names no real Bambu Studio has, so that an installed one does not answer instead
  const bbl = path.join(work, 'studio');
  const put = (rel, data) => {
    fs.mkdirSync(path.dirname(path.join(bbl, rel)), { recursive: true });
    fs.writeFileSync(path.join(bbl, rel), typeof data === 'string' ? data : JSON.stringify(data));
  };
  const P = 'Bambu Lab T9 0.4 nozzle';
  const P6 = 'Bambu Lab T9 0.6 nozzle';
  const variants = ['Direct Drive Standard', 'Direct Drive High Flow'];
  const sys = (name, d) => put(`system/BBL/filament/${name}.json`, { name, type: 'filament', from: 'system', ...d });
  const own = (account, name, d) => put(`user/${account}/filament/${name}.json`, { name: path.basename(name), from: 'User', ...d });
  for (const m of [P, P6]) put(`system/BBL/machine/${m}.json`, { name: m, printer_model: 'Bambu Lab T9', nozzle_diameter: [m === P ? '0.4' : '0.6'], printable_area: ['0x0', '256x0', '256x256', '0x256'] });
  put('system/BBL/process/0.20mm Standard @BBL T9.json', { name: '0.20mm Standard @BBL T9', layer_height: '0.2' });
  sys('Bambu Zilk @base', { filament_id: 'GFX05', filament_type: ['PLA'], textured_plate_temp: ['55'], filament_extruder_variant: variants });
  sys('Bambu Zilk @BBL T9', { inherits: 'Bambu Zilk @base', nozzle_temperature: ['230', '228'], filament_max_volumetric_speed: ['12', '14'], compatible_printers: [P] });
  sys('Bambu Zilk @BBL T9 0.6 nozzle', { inherits: 'Bambu Zilk @base', nozzle_temperature: ['231', '229'], compatible_printers: [P6] });
  sys('Bambu Outdoor ASA @BBL T9', { filament_id: 'GFX01', filament_type: ['ASA'], nozzle_temperature: ['260'], compatible_printers: [P] });
  const ZILK = 'Bambu Zilk @BBL T9 - Tuned тест';
  own('42', ZILK, { inherits: 'Bambu Zilk @BBL T9', filament_extruder_variant: [...variants].reverse(), nozzle_temperature: ['nil', '236'], textured_plate_temp: ['61'] });
  own('42', 'base/Garage spool @Bambu Lab T9 0.4 nozzle', { inherits: '', filament_id: 'Pabc', filament_type: ['PETG'], nozzle_temperature: ['244'], compatible_printers: [P] });
  own('42', 'Orphan', { inherits: 'Bambu Gone @BBL T9', nozzle_temperature: ['200'] });
  put('user/42/filament/Broken.json', '{"name');
  own('77', 'Other account', { inherits: 'Bambu Zilk @BBL T9' });
  const conf = (over = {}) => put('BambuStudio.conf', `${JSON.stringify({
    app: { preset_folder: '42', user_last_selected_machine: 'SERIAL-2' }, access_code: { 'SERIAL-2': 'SECRET' }, presets: { machine: P },
    ams_filament_ids: { 'SERIAL-1': 'GFX01,', 'SERIAL-2': 'GFX05,,Pabc,GFZZZ,' }, ...over })}\n# MD5 checksum 00\n`);
  conf();
  const userFiles = () => fs.readdirSync(bbl, { recursive: true }).map(String).sort().map((f) => { const q = path.join(bbl, f); return fs.statSync(q).isFile() ? f + fs.readFileSync(q, 'utf8') : f; }).join('\n');
  const untouched = userFiles();
  ENV.SOMA_BAMBU_DATA = bbl;
  r = await soma('--mine', '--json');
  const mine = JSON.parse(r.out);
  check('AMS of the selected printer: slots, own filament, empty slot left out, unknown one named by its id', JSON.stringify(mine.ams.map((a) => [a.slot, a.name, a.material]))
    === JSON.stringify([[1, 'Bambu Zilk', 'pla'], [3, 'Garage spool', 'petg'], [4, null, null]]), JSON.stringify(mine.ams));
  check('Own presets: only this account, without a broken file and one whose parent is gone', JSON.stringify(mine.own_presets.map((o) => o.name).sort())
    === JSON.stringify([ZILK, 'Garage spool @Bambu Lab T9 0.4 nozzle'].sort()), JSON.stringify(mine.own_presets));
  check('What an own preset changes', JSON.stringify(mine.own_presets.find((o) => o.name === ZILK).changes) === JSON.stringify({ textured_plate_temp: ['55', '61'], nozzle_temperature: ['230', '236'] }), r.out);
  r = await soma('--mine');
  const where = await run(['-m', 'soma', 'bambu-settings', '--where']);
  check('Neither the serial number nor the access code is shown', r.out.includes('slot 1: Bambu Zilk') && !/SERIAL|SECRET/.test(r.out + r.err + where.out + where.err), r.out + where.out);
  r = await soma('Zilk', '--offline');
  check('Lookup: Bambu\'s preset, with the own one below it', r.out.includes('Bambu Studio preset: Bambu Zilk @BBL T9 (') && r.out.includes('nozzle: 230 °C') && r.out.includes(`"${ZILK}": textured_plate_temp 61 instead of 55`), r.out + r.err);
  r = await soma('garage', 'spool', '--offline');
  check('Lookup: an own preset by a short name', r.code === 0 && r.out.includes('made by the user') && r.out.includes('nozzle: 244 °C') && r.out.startsWith('PETG:'), r.out + r.err);
  r = await soma('--heat', '80', '--outdoor');
  check('Suggestions: says that nothing in the AMS fits', /In the AMS .*none of these materials, only Bambu Zilk, Garage spool/.test(r.out), r.out);
  r = await soma('--strong');
  check('Suggestions: names what fits in the AMS', /In the AMS .*of these materials: Bambu Zilk, Garage spool$/m.test(r.out), r.out);
  const settings = async () => JSON.parse((await run(['-c', 'import sys, zipfile; print(zipfile.ZipFile(sys.argv[1]).read("Metadata/project_settings.config").decode())', path.join(dir, 'out.3mf')])).out);
  r = await exportWith({ filament: ['Zilk', ZILK, 'Garage spool'], objects: { Clip: { filament: 3, needs: { heat: 90 } }, Duct: { filament: 2 } } });
  let ps = await settings();
  check('Export: own values over the parent\'s, matched by extruder variant ("nil" keeps the parent\'s)', r.code === 0
    && JSON.stringify(ps.nozzle_temperature) === JSON.stringify(['230', '228', '236', '228', '244']) && ps.textured_plate_temp[1] === '61', r.log + JSON.stringify([ps.nozzle_temperature, ps.textured_plate_temp]));
  check('Export: the file names the own preset, its parent and its changes', ps.filament_settings_id[1] === ZILK && ps.inherits_group.length === 5 && ps.inherits_group[2] === 'Bambu Zilk @BBL T9' && ps.inherits_group[1] === ''
    && ps.different_settings_to_system[2].split(';').sort().join() === 'nozzle_temperature,textured_plate_temp' && ps.different_settings_to_system[1] === '', JSON.stringify([ps.inherits_group, ps.different_settings_to_system]));
  check('Export: a freely named preset is checked by its filament type', /filament of Clip: PETG gives way at 90 °C/.test(r.log), r.log);
  r = await exportWith({ nozzle: 0.6, filament: ZILK });
  ps = await settings();
  check('Export: an own preset for another nozzle is not used, with a warning', ps.filament_settings_id[0] === 'Bambu Zilk @BBL T9 0.6 nozzle' && r.log.includes(`your filament preset '${ZILK}' is not for`), r.log);
  check('Bambu Studio\'s files are only read', userFiles() === untouched);
  conf({ app: { preset_folder: '../42' }, ams_filament_ids: 'odd' });
  r = await soma('--mine');
  check('Odd values in Bambu Studio\'s settings do no harm', r.code === 0 && r.out.includes('nothing saved') && r.out.includes('Bambu Studio: none'), r.out + r.err);
  fs.rmSync(path.join(bbl, 'BambuStudio.conf'));
  r = await soma('--mine');
  check('No settings file: said so', r.code === 0 && r.out.includes('nothing saved'), r.out + r.err);
  delete ENV.SOMA_BAMBU_DATA;

  // ---- 7) The menu entry in the app ------------------------------------------------------------------------------------
  asked['/ofd'] = asked['/spool'] = 0;
  app = await startApp({ name: 'filament', env: { ...DB_ENV, NO_PROXY: '127.0.0.1' } });
  await app.waitFor('app ready', () => !!window.__t && !!window.__t.project(), 90000);
  await app.ev(() => document.getElementById('btn-export').click());
  const text = () => app.ev(() => document.getElementById('filaments-sub').textContent);
  await sleep(500);
  check('Menu: nothing downloaded yet, and opening it downloads nothing', (await text()).includes('Not downloaded yet') && asked['/ofd'] === 0, await text());
  await app.ev(() => document.getElementById('btn-filaments').click());
  check('Menu: busy while downloading', await app.ev(() => document.getElementById('btn-filaments').disabled));
  await app.waitFor('download', () => !document.getElementById('btn-filaments').disabled, 120000);
  check('Menu: both databases downloaded, count and time shown', asked['/ofd'] === 1 && asked['/spool'] === 1 && /Open Filament Database: 32 filaments, updated today/.test(await text()), await text());
  check('The cache is in the app data', fs.existsSync(path.join(app.ud, 'filament-db', 'open-filament-database.json')));
  if (process.env.SMOKE_SHOTS) {
    fs.mkdirSync(path.join(APP, 'test', 'shots'), { recursive: true });
    await app.ev(() => { const m = document.getElementById('menu-export'); if (m.hidden) document.getElementById('btn-export').click(); });
    await sleep(600);
    await app.screenshot(path.join(APP, 'test', 'shots', 'filament-menu.png')).catch((e) => console.log('Screenshot:', e.message));
  }
  answers['/ofd'] = answers['/spool'] = DOWN;
  await app.ev(() => document.getElementById('btn-filaments').click());
  await app.waitFor('failed download', () => !document.getElementById('btn-filaments').disabled, 120000);
  const toasts = await app.ev(() => document.body.innerText);
  check('Menu: when neither answers it says so and keeps the last download', toasts.includes('Filament data was not updated') && /32 filaments/.test(await text()), await text());
  const errors = app.page.errors.filter((e) => !/favicon/i.test(e));
  check('No console errors in the renderer', errors.length === 0, errors.slice(0, 2).join(' | ').slice(0, 200));
} catch (e) {
  console.log('ABORTED:', e.message);
  t.fail();
}
if (app) { await app.stop(); cleanup(app.ud); }
srv.close();
cleanup(work);
console.log(t.fails ? `\n${t.fails} failed` : '\nAll OK');
process.exit(t.fails ? 1 : 0);
