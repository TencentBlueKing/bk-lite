const notice = (added: string, kept = added) => ({ added, kept });

const NOTICE_KEYS = {
  'radar-required': notice('dashboard.aiSkipRadarAdded', 'dashboard.aiSkipRadarKept'),
  'card-title-required': notice('dashboard.aiSkipCardTitleAdded', 'dashboard.aiSkipCardTitleKept'),
  'card-leading-required': notice('dashboard.aiSkipCardLeadingAdded', 'dashboard.aiSkipCardLeadingKept'),
  'query-failed': notice('dashboard.aiSkipQueryFailedAdded', 'dashboard.aiSkipQueryFailedKept'),
  'no-overlap': notice('dashboard.aiSkipNoOverlapAdded', 'dashboard.aiSkipNoOverlapKept'),
  'filter-remove-ignored': notice('dashboard.aiSkipFilterKept'),
  'filter-unmatched': notice('dashboard.aiSkipFilterUnmatched'),
  'dashboard-no-auto-scroll': notice('dashboard.aiSkipDashboardScroll'),
  'screen-chart-unsupported': notice('dashboard.aiSkipScreenChart', 'dashboard.aiSkipScreenChartKept'),
  'screen-scroll-unsupported': notice('dashboard.aiSkipScreenScroll'),
  'screen-no-groups': notice('dashboard.aiSkipScreenGroups'),
  'screen-target-unknown': notice('dashboard.aiSkipScreenTarget'),
  'screen-viewport-invalid': notice('dashboard.aiSkipScreenViewport'),
  'screen-chrome-invalid': notice('dashboard.aiSkipScreenChrome', 'dashboard.aiSkipScreenChromeKept'),
  'screen-widget-rejected': notice('dashboard.aiSkipScreenWidgetRejected', 'dashboard.aiSkipScreenWidgetRejectedKept'),
  'overlay-series-conflict': notice('dashboard.aiSkipOverlaySeriesConflict'),
  'query-concat': notice('dashboard.aiSkipQueryConcat'),
  'query-self': notice('dashboard.aiSkipQuerySelf'),
  'query-missing': notice('dashboard.aiSkipQueryMissing'),
  'query-type': notice('dashboard.aiSkipQueryType'),
  'query-ambiguous': notice('dashboard.aiSkipQueryAmbiguous'),
  'query-cycle': notice('dashboard.aiSkipQueryCycle'),
  'query-depth': notice('dashboard.aiSkipQueryDepth'),
  'query-invalid': notice('dashboard.aiSkipQueryInvalid'),
  'options-source-invalid': notice('dashboard.aiSkipOptionsSourceAdded', 'dashboard.aiSkipOptionsSourceKept'),
  'static-options-invalid': notice('dashboard.aiSkipStaticOptionsAdded', 'dashboard.aiSkipStaticOptionsKept'),
  'component-switch-unsupported': notice('dashboard.aiSkipComponentSwitchUnsupported'),
  'component-switch-extra': notice('dashboard.aiSkipComponentSwitchExtra'),
  'component-switch-control': notice('dashboard.aiSkipComponentSwitchControl'),
  'group-unmatched': notice('dashboard.aiSkipGroupUnmatchedAdded', 'dashboard.aiSkipGroupUnmatchedKept'),
} as const;

export type ProposalSkipReason = keyof typeof NOTICE_KEYS;

export interface ProposalSkip {
  i?: string;
  name?: string;
  reason: ProposalSkipReason;
  kept?: boolean;
  /** 上游引用的显示名。 */
  ref?: string;
  /** 上游依赖链的显示名。 */
  path?: string;
  removed?: { i: string; name?: string }[];
}

const WIDGET_SKIP_REASONS = new Set<ProposalSkipReason>([
  'radar-required',
  'card-title-required',
  'card-leading-required',
  'query-failed',
  'no-overlap',
]);

const labelOf = (item: { i?: string; name?: string }) => {
  if (item.name && item.i && item.name !== item.i) return `${item.name} (${item.i})`;
  return item.name || item.i || '';
};

export const proposalSkipMessageParts = (
  skip: Pick<ProposalSkip, 'i' | 'name' | 'kept' | 'ref' | 'path' | 'removed'> & { reason?: string },
): Array<{ key: string; values: Record<string, string> }> => {
  const keys = skip.reason ? NOTICE_KEYS[skip.reason as ProposalSkipReason] : undefined;
  if (!keys) return [];
  const parts: Array<{ key: string; values: Record<string, string> }> = [{
    key: skip.kept ? keys.kept : keys.added,
    values: { label: labelOf(skip), ref: skip.ref || '', path: skip.path || '' },
  }];
  if (!skip.kept && skip.removed?.length) {
    const names = skip.removed.map((item) => labelOf(item)).filter(Boolean).join(', ');
    if (names) {
      parts.push({ key: 'dashboard.aiSkipRemovedNote', values: { names } });
    }
  }
  return parts;
};

export const explainProposalSkips = (
  skips: readonly ProposalSkip[],
  layout: readonly { i: string; name?: string }[],
  proposal: { layout?: readonly { i?: string; id?: string; name?: string; removed?: boolean }[] },
): ProposalSkip[] => {
  const removed = (proposal.layout || []).flatMap((item) => {
    const id = item.i || item.id;
    if (!item.removed || !id) return [];
    const stored = layout.find((widget) => widget.i === id);
    return [{ i: id, name: item.name || stored?.name }];
  });
  const seen = new Set<string>();
  const next: ProposalSkip[] = [];
  skips.forEach((skip) => {
    const token = `${skip.reason}:${skip.i || ''}:${skip.name || ''}:${skip.ref || ''}:${skip.path || ''}`;
    if (seen.has(token)) return;
    seen.add(token);
    const kept = skip.kept ?? Boolean(skip.i && layout.some((item) => item.i === skip.i));
    const removedWith = !kept && WIDGET_SKIP_REASONS.has(skip.reason)
      ? (skip.removed?.length ? skip.removed : (removed.length ? removed : undefined))
      : undefined;
    next.push({ ...skip, kept, removed: removedWith });
  });
  return next;
};

export const optionsSourceSkipKept = (
  skip: { i?: string; name?: string },
  filters: readonly { id: string; key?: string }[],
  layout: readonly {
    i: string;
    valueConfig?: {
      dataSourceParams?: readonly { name?: string }[];
      sources?: readonly { dataSourceParams?: readonly { name?: string }[] }[];
    };
  }[],
): boolean => {
  if (skip.i && filters.some((filter) => filter.id === skip.i || filter.key === skip.i)) return true;
  const widget = skip.i ? layout.find((item) => item.i === skip.i) : undefined;
  if (!widget || !skip.name) return false;
  const params = [
    ...(widget.valueConfig?.dataSourceParams || []),
    ...(widget.valueConfig?.sources || []).flatMap((source) => source.dataSourceParams || []),
  ];
  return params.some((param) => param.name === skip.name);
};
