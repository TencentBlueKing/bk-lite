export const ORG_SWITCH_START_MARK = 'org-switch:start';
export const ORG_SWITCH_READY_MARK = 'org-switch:ready';
export const ORG_SWITCH_MEASURE = 'org-switch';

export const ORG_SWITCH_PERF_STORAGE_KEY = 'org-switch-perf';

const GLOBAL_LOADER_SELECTOR = '[role="status"][aria-label="Loading"].fixed';

let armed = false;
let firstApiSettled = false;
let loaderGone = false;
let measured = false;
let loaderObserver: MutationObserver | null = null;
let resourceObserver: PerformanceObserver | null = null;

export function isOrgSwitchPerfEnabled(): boolean {
  if (typeof localStorage === 'undefined') {
    return false;
  }
  try {
    return localStorage.getItem(ORG_SWITCH_PERF_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

export function markOrgSwitchStart(): void {
  if (!isOrgSwitchPerfEnabled() || typeof performance === 'undefined') {
    return;
  }
  stopReadyObservers();
  armed = false;
  measured = false;
  performance.mark(ORG_SWITCH_START_MARK);
  armReadyObserver();
}

function armReadyObserver(): void {
  if (armed || typeof window === 'undefined') {
    return;
  }
  armed = true;
  firstApiSettled = false;
  measured = false;
  loaderGone = !document.querySelector(GLOBAL_LOADER_SELECTOR);
  observeLoader();
  observeFirstMainApi();
  maybeMeasure();
}

function stopReadyObservers(): void {
  loaderObserver?.disconnect();
  loaderObserver = null;
  resourceObserver?.disconnect();
  resourceObserver = null;
}

function observeLoader(): void {
  const sync = () => {
    loaderGone = !document.querySelector(GLOBAL_LOADER_SELECTOR);
    maybeMeasure();
  };
  sync();
  loaderObserver = new MutationObserver(sync);
  loaderObserver.observe(document.documentElement, { childList: true, subtree: true });
}

function startMarkTime(): number {
  const marks = performance.getEntriesByName(ORG_SWITCH_START_MARK, 'mark');
  const last = marks[marks.length - 1];
  return last ? last.startTime : 0;
}

export function isMainContentApi(url: string): boolean {
  if (!url.includes('/api/proxy/')) {
    return false;
  }
  if (url.includes('/api/auth')) {
    return false;
  }
  if (url.includes('/core/api/login_info')) {
    return false;
  }
  if (url.includes('/api/versions')) {
    return false;
  }
  return true;
}

function observeFirstMainApi(): void {
  const threshold = startMarkTime();
  const consider = (entry: PerformanceResourceTiming) => {
    if (firstApiSettled || measured) {
      return;
    }
    if (entry.startTime < threshold) {
      return;
    }
    if (!isMainContentApi(entry.name)) {
      return;
    }
    if (entry.responseEnd > 0) {
      firstApiSettled = true;
      maybeMeasure();
    }
  };

  performance.getEntriesByType('resource').forEach((entry) => {
    consider(entry as PerformanceResourceTiming);
  });

  resourceObserver = new PerformanceObserver((list) => {
    list.getEntries().forEach((entry) => {
      consider(entry as PerformanceResourceTiming);
    });
  });
  resourceObserver.observe({ type: 'resource', buffered: true });
}

function maybeMeasure(): void {
  if (measured || !armed || !loaderGone || !firstApiSettled) {
    return;
  }
  measured = true;
  performance.mark(ORG_SWITCH_READY_MARK);
  try {
    performance.measure(
      ORG_SWITCH_MEASURE,
      ORG_SWITCH_START_MARK,
      ORG_SWITCH_READY_MARK,
    );
  } catch {
    // The timeline can drop a mark between the two calls.
  }
  stopReadyObservers();
}
