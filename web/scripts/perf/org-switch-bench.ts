/**
 * Org-switch frontend bench.
 *
 * Does not start, rebuild, or kill the Next.js server. Point it at a console
 * that is already running, or skip the browser and feed durations.
 *
 * Manual (10 switches each; record white screen yes/no):
 *   1. In the open console, run localStorage.setItem('org-switch-perf', '1').
 *      The production build on :3000 reads this at the next switch. No rebuild.
 *   2. Sign in. Keep DevTools Performance or `performance.getEntriesByName('org-switch')`.
 *   3. CMDB homepage: /cmdb/assetData — switch org 10 times (right-top org picker).
 *   4. Monitor homepage: /monitor/view — 10 switches.
 *   5. Alerts homepage: /alarm/alarms — 10 switches.
 *   6. Same document, no reload. After each switch, wait until the first
 *      main-content /api/proxy request finishes. login_info, /api/auth, and
 *      /api/versions are not main content. Copy the org-switch measure duration.
 *   7. White screen: after that request, a fullscreen loader is still up or main is empty.
 *
 * From a JSON list of durations (no browser):
 *   pnpm exec tsx scripts/perf/org-switch-bench.ts --from-json durations.json
 *
 * durations.json:
 *   { "cmdb": [120, 130], "monitor": [200], "alerts": [180], "whiteScreen": {"cmdb": false} }
 *
 * Optional Playwright (does not launch a webServer; reuse PLAYWRIGHT_BASE_URL):
 *   PLAYWRIGHT_BASE_URL=http://127.0.0.1:3000 pnpm exec tsx scripts/perf/org-switch-bench.ts --browser
 */

import { isMainContentApi, ORG_SWITCH_PERF_STORAGE_KEY } from '../../src/app/(core)/orgSwitchPerf';

type ModuleKey = 'cmdb' | 'monitor' | 'alerts';

const HOMEPAGES: Record<ModuleKey, string> = {
  cmdb: '/cmdb/assetData',
  monitor: '/monitor/view',
  alerts: '/alarm/alarms',
};

export function percentile(values: number[], p: number): number | null {
  if (!values.length) {
    return null;
  }
  const xs = [...values].sort((a, b) => a - b);
  if (xs.length === 1) {
    return xs[0];
  }
  const rank = (xs.length - 1) * (p / 100);
  const low = Math.floor(rank);
  const high = Math.ceil(rank);
  if (low === high) {
    return xs[low];
  }
  return xs[low] * (high - rank) + xs[high] * (rank - low);
}

export function summarize(durations: number[]): {
  n: number;
  p50: number | null;
  p95: number | null;
  max: number | null;
} {
  return {
    n: durations.length,
    p50: percentile(durations, 50),
    p95: percentile(durations, 95),
    max: durations.length ? Math.max(...durations) : null,
  };
}

function printTable(
  rows: Array<{ module: string; n: number; p50: number | null; p95: number | null; max: number | null; whiteScreen: boolean | null }>,
): void {
  console.log('| module | n | p50_ms | p95_ms | max_ms | white_screen |');
  console.log('| --- | --- | --- | --- | --- | --- |');
  for (const row of rows) {
    const ws = row.whiteScreen == null ? '' : row.whiteScreen ? 'yes' : 'no';
    console.log(
      `| ${row.module} | ${row.n} | ${fmt(row.p50)} | ${fmt(row.p95)} | ${fmt(row.max)} | ${ws} |`,
    );
  }
}

function fmt(value: number | null): string {
  return value == null ? '' : value.toFixed(1);
}

async function fromJson(path: string): Promise<void> {
  const { readFile } = await import('node:fs/promises');
  const parsed = JSON.parse(await readFile(path, 'utf8')) as {
    cmdb?: number[];
    monitor?: number[];
    alerts?: number[];
    whiteScreen?: Partial<Record<ModuleKey, boolean>>;
  };
  const rows = (Object.keys(HOMEPAGES) as ModuleKey[]).map((module) => ({
    module,
    ...summarize(parsed[module] || []),
    whiteScreen: parsed.whiteScreen?.[module] ?? null,
  }));
  printTable(rows);
}

async function fromBrowser(): Promise<void> {
  const { chromium } = await import('@playwright/test');
  const baseURL = process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:3000';
  const switches = Number(process.env.ORG_SWITCH_ROUNDS || 10);
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  await page.addInitScript((key) => {
    localStorage.setItem(key, '1');
  }, ORG_SWITCH_PERF_STORAGE_KEY);
  const rows: Array<{
    module: string;
    n: number;
    p50: number | null;
    p95: number | null;
    max: number | null;
    whiteScreen: boolean | null;
  }> = [];
  try {
    for (const module of Object.keys(HOMEPAGES) as ModuleKey[]) {
      await page.goto(`${baseURL}${HOMEPAGES[module]}`, { waitUntil: 'domcontentloaded' });
      const durations: number[] = [];
      let whiteScreen = false;
      for (let i = 0; i < switches; i += 1) {
        const mainContentSettled = page.waitForResponse(
          (response) => isMainContentApi(response.url()),
          { timeout: 30_000 },
        );
        await page.getByText('组织', { exact: false }).first().click().catch(() => undefined);
        const tree = page.locator('.ant-tree-treenode').nth(1);
        if (await tree.count()) {
          await tree.click();
        }
        await mainContentSettled.catch(() => undefined);
        const duration = await page.evaluate(() => {
          const entries = performance.getEntriesByName('org-switch');
          const last = entries[entries.length - 1] as PerformanceMeasure | undefined;
          return last?.duration ?? null;
        });
        if (typeof duration === 'number') {
          durations.push(duration);
        }
        const blank = await page.evaluate(() => {
          const loader = document.querySelector('[role="status"][aria-label="Loading"].fixed');
          const main = document.querySelector('main');
          return Boolean(loader) || (main != null && main.childElementCount === 0);
        });
        if (blank) {
          whiteScreen = true;
        }
      }
      rows.push({ module, ...summarize(durations), whiteScreen });
    }
  } finally {
    await browser.close();
  }
  printTable(rows);
}

async function main(): Promise<void> {
  const args = process.argv.slice(2);
  const jsonIdx = args.indexOf('--from-json');
  if (jsonIdx >= 0 && args[jsonIdx + 1]) {
    await fromJson(args[jsonIdx + 1]);
    return;
  }
  if (args.includes('--browser')) {
    await fromBrowser();
    return;
  }
  console.log('Pass --from-json <file> or --browser. See the file header for manual steps.');
}

if (import.meta.url === `file://${process.argv[1]}`) {
  void main();
}
