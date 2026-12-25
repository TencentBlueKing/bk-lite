import type { ScreenProposal } from '@/app/ops-analysis/utils/applyScreenProposal';
import { readCanvasWriteGrant, type CanvasWriteGrant } from '@/app/ops-analysis/utils/canvasWriteGrant';
import type { ProposalSkip, ProposalSkipReason } from '@/app/ops-analysis/utils/proposalSkipNotice';

export const SCREEN_APPLY_TOOL = 'prepare_screen_proposal';
export const SCREEN_APPLY_ACTION = 'screen_config_apply';

const SCREEN_SKIP_REASONS = new Set<ProposalSkipReason>([
  'radar-required',
  'card-title-required',
  'card-leading-required',
  'filter-remove-ignored',
  'filter-unmatched',
  'screen-chart-unsupported',
  'screen-scroll-unsupported',
  'screen-no-groups',
  'screen-target-unknown',
  'screen-viewport-invalid',
  'screen-chrome-invalid',
  'screen-widget-rejected',
]);

export interface ScreenApplyAction {
  screenId: unknown;
  proposal: ScreenProposal;
  skips?: ProposalSkip[];
  taskSeq?: number;
  proposalId?: string;
  requestTurn?: number;
  baseRevision?: number;
  sessionEpoch?: string;
  grant?: CanvasWriteGrant;
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value);

const readProposal = (value: unknown): ScreenProposal | null => {
  if (typeof value === 'string') {
    try {
      return readProposal(JSON.parse(value));
    } catch {
      return null;
    }
  }
  return isRecord(value) ? (value as ScreenProposal) : null;
};

const readSkip = (value: unknown): ProposalSkip | null => {
  if (!isRecord(value) || typeof value.reason !== 'string') return null;
  if (!SCREEN_SKIP_REASONS.has(value.reason as ProposalSkipReason)) return null;
  return {
    reason: value.reason as ProposalSkipReason,
    ...(typeof value.i === 'string' ? { i: value.i } : {}),
    ...(typeof value.name === 'string' ? { name: value.name } : {}),
    ...(typeof value.kept === 'boolean' ? { kept: value.kept } : {}),
  };
};

/** 只认大屏应用动作。仪表盘动作在这里被忽略。 */
export const readScreenApplyAction = (content: string): ScreenApplyAction | null => {
  let parsed: unknown;
  try {
    parsed = JSON.parse(content);
  } catch {
    return null;
  }
  if (!isRecord(parsed)) return null;
  const payload = isRecord(parsed.data) ? parsed.data : parsed;
  const pageAction = payload.pageAction;
  if (!isRecord(pageAction) || pageAction.name !== SCREEN_APPLY_ACTION) return null;
  const value = pageAction.value;
  if (!isRecord(value)) return null;
  const proposal = readProposal(value.proposal);
  if (!proposal) return null;
  const skips = Array.isArray(value.skips)
    ? value.skips.flatMap((item) => {
      const skip = readSkip(item);
      return skip ? [skip] : [];
    })
    : undefined;
  return {
    screenId: value.screenId,
    proposal,
    ...(skips?.length ? { skips } : {}),
    ...(typeof value.taskSeq === 'number' ? { taskSeq: value.taskSeq } : {}),
    ...(typeof value.proposalId === 'string' ? { proposalId: value.proposalId } : {}),
    ...(typeof value.requestTurn === 'number' ? { requestTurn: value.requestTurn } : {}),
    ...(typeof value.baseRevision === 'number' ? { baseRevision: value.baseRevision } : {}),
    ...(typeof value.sessionEpoch === 'string' ? { sessionEpoch: value.sessionEpoch } : {}),
    ...(readCanvasWriteGrant(value.grant) ? { grant: readCanvasWriteGrant(value.grant)! } : {}),
  };
};
