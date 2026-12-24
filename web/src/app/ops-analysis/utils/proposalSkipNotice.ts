export type ProposalSkipReason =
  | 'radar-required'
  | 'card-title-required'
  | 'card-leading-required'
  | 'query-failed'
  | 'no-overlap'
  | 'filter-remove-ignored'
  | 'filter-unmatched'
  | 'dashboard-no-auto-scroll'
  | 'screen-chart-unsupported'
  | 'screen-scroll-unsupported'
  | 'screen-no-groups'
  | 'screen-target-unknown'
  | 'screen-viewport-invalid'
  | 'screen-chrome-invalid'
  | 'screen-widget-rejected'
  | 'overlay-series-conflict'
  | 'query-concat'
  | 'query-self'
  | 'query-missing'
  | 'query-type'
  | 'query-ambiguous'
  | 'query-cycle'
  | 'query-depth'
  | 'query-invalid'
  | 'options-source-invalid'
  | 'static-options-invalid'
  | 'component-switch-unsupported'
  | 'component-switch-extra'
  | 'component-switch-control'
  | 'group-unmatched';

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

const NOTICE_KEYS: Record<ProposalSkipReason, { added: string; kept: string }> = {
  'radar-required': {
    added: 'dashboard.aiSkipRadarAdded',
    kept: 'dashboard.aiSkipRadarKept',
  },
  'card-title-required': {
    added: 'dashboard.aiSkipCardTitleAdded',
    kept: 'dashboard.aiSkipCardTitleKept',
  },
  'card-leading-required': {
    added: 'dashboard.aiSkipCardLeadingAdded',
    kept: 'dashboard.aiSkipCardLeadingKept',
  },
  'query-failed': {
    added: 'dashboard.aiSkipQueryFailedAdded',
    kept: 'dashboard.aiSkipQueryFailedKept',
  },
  'no-overlap': {
    added: 'dashboard.aiSkipNoOverlapAdded',
    kept: 'dashboard.aiSkipNoOverlapKept',
  },
  'filter-remove-ignored': {
    added: 'dashboard.aiSkipFilterKept',
    kept: 'dashboard.aiSkipFilterKept',
  },
  'filter-unmatched': {
    added: 'dashboard.aiSkipFilterUnmatched',
    kept: 'dashboard.aiSkipFilterUnmatched',
  },
  'dashboard-no-auto-scroll': {
    added: 'dashboard.aiSkipDashboardScroll',
    kept: 'dashboard.aiSkipDashboardScroll',
  },
  'screen-chart-unsupported': {
    added: 'dashboard.aiSkipScreenChart',
    kept: 'dashboard.aiSkipScreenChartKept',
  },
  'screen-scroll-unsupported': {
    added: 'dashboard.aiSkipScreenScroll',
    kept: 'dashboard.aiSkipScreenScroll',
  },
  'screen-no-groups': {
    added: 'dashboard.aiSkipScreenGroups',
    kept: 'dashboard.aiSkipScreenGroups',
  },
  'screen-target-unknown': {
    added: 'dashboard.aiSkipScreenTarget',
    kept: 'dashboard.aiSkipScreenTarget',
  },
  'screen-viewport-invalid': {
    added: 'dashboard.aiSkipScreenViewport',
    kept: 'dashboard.aiSkipScreenViewport',
  },
  'screen-chrome-invalid': {
    added: 'dashboard.aiSkipScreenChrome',
    kept: 'dashboard.aiSkipScreenChromeKept',
  },
  'screen-widget-rejected': {
    added: 'dashboard.aiSkipScreenWidgetRejected',
    kept: 'dashboard.aiSkipScreenWidgetRejectedKept',
  },
  'overlay-series-conflict': {
    added: 'dashboard.aiSkipOverlaySeriesConflict',
    kept: 'dashboard.aiSkipOverlaySeriesConflict',
  },
  'query-concat': {
    added: 'dashboard.aiSkipQueryConcat',
    kept: 'dashboard.aiSkipQueryConcat',
  },
  'query-self': {
    added: 'dashboard.aiSkipQuerySelf',
    kept: 'dashboard.aiSkipQuerySelf',
  },
  'query-missing': {
    added: 'dashboard.aiSkipQueryMissing',
    kept: 'dashboard.aiSkipQueryMissing',
  },
  'query-type': {
    added: 'dashboard.aiSkipQueryType',
    kept: 'dashboard.aiSkipQueryType',
  },
  'query-ambiguous': {
    added: 'dashboard.aiSkipQueryAmbiguous',
    kept: 'dashboard.aiSkipQueryAmbiguous',
  },
  'query-cycle': {
    added: 'dashboard.aiSkipQueryCycle',
    kept: 'dashboard.aiSkipQueryCycle',
  },
  'query-depth': {
    added: 'dashboard.aiSkipQueryDepth',
    kept: 'dashboard.aiSkipQueryDepth',
  },
  'query-invalid': {
    added: 'dashboard.aiSkipQueryInvalid',
    kept: 'dashboard.aiSkipQueryInvalid',
  },
  'options-source-invalid': {
    added: 'dashboard.aiSkipOptionsSourceAdded',
    kept: 'dashboard.aiSkipOptionsSourceKept',
  },
  'static-options-invalid': {
    added: 'dashboard.aiSkipStaticOptionsAdded',
    kept: 'dashboard.aiSkipStaticOptionsKept',
  },
  'component-switch-unsupported': {
    added: 'dashboard.aiSkipComponentSwitchUnsupported',
    kept: 'dashboard.aiSkipComponentSwitchUnsupported',
  },
  'component-switch-extra': {
    added: 'dashboard.aiSkipComponentSwitchExtra',
    kept: 'dashboard.aiSkipComponentSwitchExtra',
  },
  'component-switch-control': {
    added: 'dashboard.aiSkipComponentSwitchControl',
    kept: 'dashboard.aiSkipComponentSwitchControl',
  },
  'group-unmatched': {
    added: 'dashboard.aiSkipGroupUnmatchedAdded',
    kept: 'dashboard.aiSkipGroupUnmatchedKept',
  },
};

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
