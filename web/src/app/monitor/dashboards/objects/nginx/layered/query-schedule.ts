import { runWithConcurrency } from '../../../shared/utils/concurrency';
import type { NginxQueryResult } from './model';
import { readInstantSamples, readRangeSeries } from './model';
import { NGINX_PRO_QUERIES, type NginxQuerySpec } from '../queries';
import { focusCardQueries, NGINX_CARD_QUERIES, type NginxQueryPhase } from './query-phase';

/**
 * 概览和连接签用的 stub 查询。放在队首，保证先被领走。
 * 站点 / 上游 VTS 不在这里，避免未展示的查询占住并发槽。
 */
export const NGINX_OVERVIEW_FIRST_KEYS = [
  'stubFresh',
  'conn',
  'requestsRate',
  'acceptsRate',
  'handledRate',
  'droppedWindow',
  'requestsTotal'
] as const;

/** 决定有没有站点 / 上游签。排在首屏查询之后，不和首屏抢前四个槽。 */
export const NGINX_CAPABILITY_KEYS = ['serverCap', 'upstreamCap'] as const;

export const NGINX_QUERY_CONCURRENCY = 4;

export type NginxVisibleTab = 'overview' | 'connections' | 'sites' | 'upstream';

const specByKey = new Map(NGINX_PRO_QUERIES.map((item) => [item.key, item]));

const uniq = (keys: readonly string[]) => {
  const seen = new Set<string>();
  const ordered: string[] = [];
  keys.forEach((key) => {
    if (seen.has(key)) return;
    seen.add(key);
    ordered.push(key);
  });
  return ordered;
};

export const nginxStartupQueryKeys = () => uniq([
  ...NGINX_OVERVIEW_FIRST_KEYS,
  ...NGINX_CAPABILITY_KEYS
]);

export const nginxQuerySpecs = (keys: readonly string[]): NginxQuerySpec[] => (
  keys.flatMap((key) => {
    const spec = specByKey.get(key);
    return spec ? [spec] : [];
  })
);

const nginxSitesQueryKeys = (filter: boolean) => uniq([
  ...NGINX_CARD_QUERIES.sitesStatus,
  ...NGINX_CARD_QUERIES.sitesTraffic,
  ...NGINX_CARD_QUERIES.sitesTime,
  ...NGINX_CARD_QUERIES.sitesRank,
  ...NGINX_CARD_QUERIES.sitesTable,
  'filterCap',
  ...(filter ? NGINX_CARD_QUERIES.filterTable : [])
]);

const nginxUpstreamQueryKeys = () => uniq([
  ...NGINX_CARD_QUERIES.upstreamTrend,
  ...NGINX_CARD_QUERIES.upstreamStatus,
  ...NGINX_CARD_QUERIES.upstreamTime,
  ...NGINX_CARD_QUERIES.upstreamTable
]);

/** 概览上已经露出来的第三张焦点卡。不含站点表、上游表这类未打开的签。 */
const nginxOverviewVtsQueryKeys = (flags: { sites: boolean; upstream: boolean }) => {
  const keys: string[] = [];
  if (flags.sites) keys.push(...focusCardQueries('sites'));
  if (flags.upstream) keys.push(...focusCardQueries('upstream'));
  if (flags.sites || flags.upstream) keys.push('starStatusStep');
  return uniq(keys);
};

export const nginxStartupSettled = (
  phases: Readonly<Record<string, NginxQueryPhase | undefined>>
) => nginxStartupQueryKeys().every((key) => {
  const phase = phases[key];
  return phase === 'ready' || phase === 'error';
});

export const nginxDeferredQueryKeys = (input: {
  flight: number;
  settledFlight: number;
  phases: Readonly<Record<string, NginxQueryPhase | undefined>>;
  tab: NginxVisibleTab;
  sites: boolean;
  upstream: boolean;
  filter: boolean;
}): readonly string[] => {
  if (input.flight === 0 || input.settledFlight !== input.flight) return [];
  if (!nginxStartupSettled(input.phases)) return [];
  if (input.tab === 'sites') return input.sites ? nginxSitesQueryKeys(input.filter) : [];
  if (input.tab === 'upstream') return input.upstream ? nginxUpstreamQueryKeys() : [];
  if (input.tab === 'overview' && (input.sites || input.upstream)) {
    return nginxOverviewVtsQueryKeys(input);
  }
  return [];
};

export const nginxQueryOutcomePhase = (failed: boolean, result: unknown): NginxQueryPhase => (
  failed || result == null ? 'error' : 'ready'
);

export const writeNginxQueryResult = (
  current: NginxQueryResult,
  spec: Pick<NginxQuerySpec, 'key' | 'instant'>,
  result: unknown,
  failed: boolean
): NginxQueryResult => {
  if (failed || result == null) return current;
  const next: NginxQueryResult = {
    range: { ...current.range },
    instant: { ...current.instant }
  };
  if (spec.instant) next.instant[spec.key] = readInstantSamples(result);
  else next.range[spec.key] = readRangeSeries(result);
  return next;
};

export const shouldApplyNginxQuery = (input: {
  flight: number;
  ticket: number;
  generation: number;
  scheduledGeneration: number;
  aborted: boolean;
}) => (
  !input.aborted
  && input.flight === input.ticket
  && input.generation === input.scheduledGeneration
);

/** 每条查询返回就回调，不等整批结束。signal 中止后不再领取下一条。 */
export const runNginxQueriesProgressively = async (
  specs: readonly NginxQuerySpec[],
  signal: AbortSignal | undefined,
  fetchQuery: (spec: NginxQuerySpec) => Promise<unknown>,
  onItem: (spec: NginxQuerySpec, result: unknown, failed: boolean) => void
) => {
  if (!specs.length) return;
  await runWithConcurrency([...specs], NGINX_QUERY_CONCURRENCY, async (spec) => {
    if (signal?.aborted) return;
    try {
      const result = await fetchQuery(spec);
      if (signal?.aborted) return;
      onItem(spec, result, false);
    } catch {
      if (signal?.aborted) return;
      onItem(spec, null, true);
    }
  }, signal);
};
