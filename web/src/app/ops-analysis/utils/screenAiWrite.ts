import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type { FilterValue } from '@/app/ops-analysis/types/dashBoard';
import {
  buildFiltersFromScreenItems,
  syncScreenFilterBindings,
} from '@/app/ops-analysis/(pages)/view/screen/utils/layoutUtils';
import {
  commitScreenEdit,
  createScreenEditSession,
  type ScreenEditDocument,
  type ScreenEditSession,
} from '@/app/ops-analysis/(pages)/view/screen/utils/screenEditHistory';
import {
  applyScreenProposal,
  proposalTargetsScreen,
  type ScreenProposal,
  type ScreenProposalItem,
} from '@/app/ops-analysis/utils/applyScreenProposal';
import type { ProposalSkip } from '@/app/ops-analysis/utils/proposalSkipNotice';
import { untouchedNodesChanged } from '@/app/ops-analysis/utils/untouchedCanvasWrite';

export interface AcceptScreenAiWriteInput {
  shareMode: boolean;
  playbackMode: boolean;
  screenId: string | number | undefined;
  editing: boolean;
  session: ScreenEditSession | null;
  document: ScreenEditDocument;
  filterValues?: Record<string, FilterValue>;
  proposal: ScreenProposal;
  allocateId: (preferred: string | undefined, used: Set<string>) => string;
  dataSources?: readonly DatasourceItem[];
}

export type AcceptScreenAiWriteResult =
  | { ok: false; reason: 'locked' | 'target' | 'schema' | 'proposal' | 'scope' }
  | { ok: true; changed: false; skips: ProposalSkip[] }
  | {
    ok: true;
    changed: true;
    startedEdit: boolean;
    session: ScreenEditSession;
    skips: ProposalSkip[];
    filterValues?: Record<string, FilterValue>;
  };

const itemId = (item: ScreenProposalItem) => item.id || item.i || '';

const needsFilterRebuild = (proposal: ScreenProposal, document: ScreenEditDocument) => {
  if (proposal.filters && proposal.filters.length > 0) return true;
  const known = new Set(document.viewSets.items.map((item) => item.id));
  return (proposal.items || []).some((item) => {
    if (item.removed || item.valueConfig || item.chartType) return true;
    const id = itemId(item);
    return !id || !known.has(id);
  });
};

const sameDocument = (left: ScreenEditDocument, right: ScreenEditDocument) => (
  JSON.stringify(left) === JSON.stringify(right)
);

/**
 * 写回当前大屏的编辑会话。分享和轮播直接拒绝。
 * 还没进入编辑时，先以当前画布为撤销起点，再记这一笔。
 */
export const acceptScreenAiWrite = (input: AcceptScreenAiWriteInput): AcceptScreenAiWriteResult => {
  if (input.shareMode || input.playbackMode) return { ok: false, reason: 'locked' };
  if (input.screenId == null || input.screenId === '') return { ok: false, reason: 'target' };
  if (!proposalTargetsScreen(input.proposal.screenId ?? 'current', input.screenId)) {
    return { ok: false, reason: 'target' };
  }
  const applied = applyScreenProposal({
    viewSets: input.document.viewSets,
    filters: input.document.filters,
    filterValues: input.filterValues || {},
    proposal: input.proposal,
    allocateId: input.allocateId,
  });
  if (applied.ok === false) return { ok: false, reason: applied.reason };

  const dataSources = input.dataSources || [];
  let viewSets = applied.viewSets;
  let filters = applied.filters;
  if (needsFilterRebuild(input.proposal, input.document)) {
    filters = buildFiltersFromScreenItems({
      viewSets,
      previousDefinitions: applied.filters,
      dataSources: [...dataSources],
    });
    viewSets = syncScreenFilterBindings({ ...viewSets, filters }, filters, [...dataSources]);
  }
  const nextDocument: ScreenEditDocument = { viewSets, filters };
  const valuesChanged = input.proposal.filterValues
    && JSON.stringify(input.filterValues || {}) !== JSON.stringify(applied.filterValues);
  const mentioned = new Set((input.proposal.items || []).map(itemId).filter(Boolean));
  if (untouchedNodesChanged(input.document.viewSets.items, nextDocument.viewSets.items, mentioned)) {
    return { ok: false, reason: 'scope' };
  }
  if (!valuesChanged && sameDocument(input.document, nextDocument)) {
    return { ok: true, changed: false, skips: applied.skips };
  }
  const base = input.editing && input.session
    ? input.session
    : createScreenEditSession(input.document);
  return {
    ok: true,
    changed: true,
    startedEdit: !input.editing,
    session: commitScreenEdit(base, { document: nextDocument }),
    skips: applied.skips,
    ...(input.proposal.filterValues ? { filterValues: applied.filterValues } : {}),
  };
};
