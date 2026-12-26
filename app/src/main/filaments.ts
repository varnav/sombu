import fs from 'node:fs';
import path from 'node:path';
import type { FilamentDb, FilamentDbResult } from '../shared/types';
import { runSoma } from './build';
import { userDataDir } from './paths';

/**
 * The open filament databases behind `soma filament` (python/soma/filamentdb.py): what is downloaded, and downloading
 * them now (Export > "Update filament data"). Otherwise a lookup downloads them once a week. The download itself is in
 * Python, so the agent's lookups and the menu share one cache in the app data.
 */
const TIMEOUT_MS = 3 * 60_000;
const TTL_S = 7 * 24 * 3600;
const SOURCES = [
  { source: 'open-filament-database', label: 'Open Filament Database' },
  { source: 'spoolmandb', label: 'SpoolmanDB' },
];
const cacheDir = () => path.join(userDataDir(), 'filament-db');

/** A line for the user from what Python printed: its last one, without the traceback. */
const lastLine = (s: string) => s.trim().split(/\r?\n/).pop()?.trim() ?? '';

async function download(): Promise<FilamentDbResult> {
  const dir = userDataDir();
  const r = await runSoma(['filament', '--update', '--json', '--cache-dir', cacheDir()], dir, TIMEOUT_MS);
  try {
    const d = JSON.parse(r.out) as { status?: unknown; databases?: FilamentDb[]; sources?: { ok?: unknown; error?: unknown }[] };
    if (!Array.isArray(d.databases)) throw new Error('no databases');
    const failed = (d.sources ?? []).filter((s) => s.ok !== true).map((s) => String(s.error ?? 'unknown error'));
    return { ok: d.status === 'ok', databases: d.databases, failed };
  } catch {
    return { ok: false, databases: [], failed: [], error: lastLine(r.err) || 'The download took too long or was stopped.' };
  }
}

/**
 * Read here and not through `soma filament --status`: the menu asks each time it opens, and every soma command takes the
 * prewarmed process that the next build should have. Same files, order and time limit as in filamentdb.py.
 */
export function filamentStatus(): FilamentDbResult {
  const databases = SOURCES.map(({ source, label }): FilamentDb => {
    try {
      const c = JSON.parse(fs.readFileSync(path.join(cacheDir(), `${source}.json`), 'utf8')) as { fetched?: unknown; records?: unknown };
      if (typeof c.fetched === 'number' && Array.isArray(c.records)) {
        return { source, label, fetched: c.fetched, count: c.records.length, stale: Date.now() / 1000 - c.fetched > TTL_S };
      }
    } catch { /* not downloaded, or unreadable: the next lookup downloads it */ }
    return { source, label, fetched: null, count: 0, stale: false };
  });
  return { ok: true, databases, failed: [] };
}

let running: Promise<FilamentDbResult> | null = null;

/** Clicking twice, or in two windows of one process, downloads once. */
export function filamentUpdate(): Promise<FilamentDbResult> {
  running ??= download().finally(() => { running = null; });
  return running;
}
