import { describe, expect, it } from 'vitest';

import { NGINX_PRO_QUERIES } from '../queries';
import { NGINX_CARD_QUERIES, phaseOf, type NginxQueryPhase } from '../layered/query-phase';
import {
  NGINX_OVERVIEW_FIRST_KEYS,
  NGINX_QUERY_CONCURRENCY,
  nginxDeferredQueryKeys,
  nginxQueryOutcomePhase,
  nginxQuerySpecs,
  nginxStartupQueryKeys,
  nginxStartupSettled,
  runNginxQueriesProgressively,
  shouldApplyNginxQuery,
  writeNginxQueryResult,
  type NginxVisibleTab
} from '../layered/query-schedule';
import type { NginxQueryResult } from '../layered/model';

const rangePayload = (value: number) => ({
  data: { result: [{ metric: { __name__: 'nginx_requests' }, values: [[10, String(value)]] }] }
});

const startupPhases = (phase: NginxQueryPhase): Record<string, NginxQueryPhase> => (
  Object.fromEntries(nginxStartupQueryKeys().map((key) => [key, phase]))
);

const deferred = (
  overrides: Partial<Parameters<typeof nginxDeferredQueryKeys>[0]> = {}
) => nginxDeferredQueryKeys({
  flight: 2,
  settledFlight: 2,
  phases: startupPhases('ready'),
  tab: 'overview',
  sites: false,
  upstream: false,
  filter: false,
  ...overrides
});

describe('nginx overview query schedule', () => {
  it('starts stub overview queries before capability probes and leaves VTS charts out', () => {
    const startup = nginxStartupQueryKeys();
    expect(startup.slice(0, NGINX_OVERVIEW_FIRST_KEYS.length)).toEqual([...NGINX_OVERVIEW_FIRST_KEYS]);
    expect(startup.slice(NGINX_OVERVIEW_FIRST_KEYS.length)).toEqual(['serverCap', 'upstreamCap']);
    expect(startup.length).toBeLessThan(12);
    expect(NGINX_PRO_QUERIES.length).toBeGreaterThan(40);
    NGINX_OVERVIEW_FIRST_KEYS.forEach((key) => {
      const spec = NGINX_PRO_QUERIES.find((item) => item.key === key);
      expect(spec?.query.includes('nginx_vts_')).toBe(false);
    });
    ['zoneRequestRate', 'upRequestRate', 'filterRequestRate', 'serverFresh', 'filterCap', 'starStatusStep'].forEach((key) => {
      expect(startup).not.toContain(key);
    });
  });

  it('does not queue hidden site or upstream queries for a stub overview', () => {
    expect(deferred()).toEqual([]);
    expect(deferred({ tab: 'connections', sites: true, upstream: true })).toEqual([]);
    expect(deferred({ flight: 2, settledFlight: 1, sites: true })).toEqual([]);
    expect(deferred({ flight: 0, settledFlight: 0, sites: true })).toEqual([]);
    const loading = startupPhases('ready');
    loading.droppedWindow = 'loading';
    expect(nginxStartupSettled(loading)).toBe(false);
    expect(deferred({ phases: loading, sites: true, tab: 'sites' })).toEqual([]);
  });

  it('loads the visible VTS card only, and the open tab when that tab is showing', () => {
    const overview = deferred({ sites: true, upstream: true });
    expect(overview).toContain('starWindowRequests');
    expect(overview).toContain('upFlags');
    expect(overview).toContain('starStatusStep');
    expect(overview).not.toContain('zoneRequestRate');
    expect(overview).not.toContain('upMemberWindowRequests');

    const sites = deferred({ tab: 'sites' as NginxVisibleTab, sites: true, filter: false });
    expect(sites).toContain('zoneRequestRate');
    expect(sites).toContain('filterCap');
    expect(sites).not.toContain('filterRequestRate');
    expect(deferred({ tab: 'sites', sites: true, filter: true })).toContain('filterRequestRate');
    expect(deferred({ tab: 'sites', sites: false })).toEqual([]);

    const upstream = deferred({ tab: 'upstream', upstream: true });
    expect(upstream).toContain('upRequestRate');
    expect(upstream).not.toContain('zoneRequestRate');
    expect(deferred({ tab: 'upstream', upstream: false })).toEqual([]);
  });
});

describe('nginx per-query publish', () => {
  it('publishes a finished card before the rest of the batch resolves', async () => {
    const keys = nginxStartupQueryKeys();
    const specs = nginxQuerySpecs(keys);
    let open = false;
    const waiters: Array<() => void> = [];
    const started: string[] = [];
    const published: string[] = [];
    const flight = runNginxQueriesProgressively(specs, undefined, (spec) => {
      started.push(spec.key);
      if (spec.key === 'stubFresh') return Promise.resolve(rangePayload(1));
      return new Promise((resolve) => {
        const settle = () => resolve(rangePayload(1));
        if (open) settle();
        else waiters.push(settle);
      });
    }, (spec) => {
      published.push(spec.key);
    });

    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(published).toEqual(['stubFresh']);
    expect(started).toContain('stubFresh');
    expect(started.length).toBeGreaterThan(NGINX_QUERY_CONCURRENCY - 1);
    expect(started.length).toBeLessThan(keys.length);
    expect(started).not.toContain('serverCap');

    open = true;
    waiters.splice(0).forEach((settle) => settle());
    await flight;
    expect(published[0]).toBe('stubFresh');
    expect(new Set(published)).toEqual(new Set(keys));
  });

  it('reports a rejected query while a sibling is still in flight', async () => {
    const specs = nginxQuerySpecs(['requestsRate', 'conn']);
    const published: Array<[string, boolean]> = [];
    let release: () => void = () => undefined;
    const flight = runNginxQueriesProgressively(specs, undefined, (spec) => {
      if (spec.key === 'requestsRate') return Promise.reject(new Error('down'));
      return new Promise((resolve) => {
        release = () => resolve(rangePayload(1));
      });
    }, (spec, _result, failed) => {
      published.push([spec.key, failed]);
    });
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(published).toEqual([['requestsRate', true]]);
    release();
    await flight;
    expect(published).toEqual([['requestsRate', true], ['conn', false]]);
  });

  it('drops results after abort and does not start the queued tail', async () => {
    const keys = nginxStartupQueryKeys();
    const specs = nginxQuerySpecs(keys);
    const release: Array<() => void> = [];
    const started: string[] = [];
    const published: string[] = [];
    const controller = new AbortController();
    const flight = runNginxQueriesProgressively(specs, controller.signal, (spec) => {
      started.push(spec.key);
      return new Promise((resolve) => {
        release.push(() => resolve(rangePayload(1)));
      });
    }, (spec) => {
      published.push(spec.key);
    });

    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(started).toHaveLength(NGINX_QUERY_CONCURRENCY);
    controller.abort();
    release.forEach((settle) => settle());
    await flight;
    expect(started).toEqual(keys.slice(0, NGINX_QUERY_CONCURRENCY));
    expect(published).toEqual([]);
  });

  it('keeps a failed query from sticking the sibling card on loading', () => {
    const requests = nginxQuerySpecs(['requestsRate'])[0];
    const dropped = nginxQuerySpecs(['droppedWindow'])[0];
    let bundle: NginxQueryResult = { range: {}, instant: {} };
    const phases: Record<string, NginxQueryPhase> = {
      requestsRate: 'loading',
      stubFresh: 'loading',
      droppedWindow: 'loading',
      conn: 'loading'
    };
    bundle = writeNginxQueryResult(bundle, requests, rangePayload(0.15), false);
    phases.requestsRate = nginxQueryOutcomePhase(false, rangePayload(0.15));
    expect(bundle.range.requestsRate?.[0]?.points).toEqual([{ time: 10, value: 0.15 }]);
    expect(phaseOf(NGINX_CARD_QUERIES.request, phases)).toBe('loading');
    phases.stubFresh = 'ready';
    expect(phaseOf(NGINX_CARD_QUERIES.request, phases)).toBe('ready');

    bundle = writeNginxQueryResult(bundle, dropped, null, true);
    phases.droppedWindow = nginxQueryOutcomePhase(true, null);
    expect(bundle.range.requestsRate?.[0]?.points[0]?.value).toBe(0.15);
    expect(bundle.instant.droppedWindow).toBeUndefined();
    expect(phaseOf(NGINX_CARD_QUERIES.droppedCount, phases)).toBe('error');
    expect(phaseOf(NGINX_CARD_QUERIES.request, phases)).toBe('ready');
    expect(phaseOf(NGINX_CARD_QUERIES.active, phases)).toBe('loading');
    expect(nginxQueryOutcomePhase(false, { data: { result: [] } })).toBe('ready');
    expect(nginxQueryOutcomePhase(false, null)).toBe('error');
  });

  it('ignores a stale flight or an older retry of the same key', () => {
    expect(shouldApplyNginxQuery({
      flight: 2,
      ticket: 2,
      generation: 1,
      scheduledGeneration: 1,
      aborted: false
    })).toBe(true);
    expect(shouldApplyNginxQuery({
      flight: 3,
      ticket: 2,
      generation: 1,
      scheduledGeneration: 1,
      aborted: false
    })).toBe(false);
    expect(shouldApplyNginxQuery({
      flight: 2,
      ticket: 2,
      generation: 2,
      scheduledGeneration: 1,
      aborted: false
    })).toBe(false);
    expect(shouldApplyNginxQuery({
      flight: 2,
      ticket: 2,
      generation: 1,
      scheduledGeneration: 1,
      aborted: true
    })).toBe(false);
  });
});
