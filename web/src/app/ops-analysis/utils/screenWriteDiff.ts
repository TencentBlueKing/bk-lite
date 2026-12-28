import { isScreenTitleFrameItem, isScreenWidgetItem } from '@/app/ops-analysis/(pages)/view/screen/utils/screenItems';
import type { ScreenItem } from '@/app/ops-analysis/types/screen';
import type { CanvasWriteCorrection } from '@/app/ops-analysis/utils/analysisTurnNotice';
import type { ScreenProposal, ScreenProposalItem } from '@/app/ops-analysis/utils/applyScreenProposal';

const FRAME_VALUES = ['panel', 'bare'] as const;

const readFrame = (item: ScreenProposalItem): string | undefined => {
  const appearance = item.valueConfig?.appearance as { frame?: unknown } | undefined;
  return typeof appearance?.frame === 'string' ? appearance.frame : undefined;
};

const itemId = (item: ScreenProposalItem) => item.id || item.i || '';

/**
 * 对照这次提交和页面落下的结果。差在封闭取值上时，带回正确字段和合法值。
 * 不解读用户原话。
 */
export const diffScreenWrite = (
  proposal: ScreenProposal,
  before: readonly ScreenItem[],
  after: readonly ScreenItem[],
): CanvasWriteCorrection[] => {
  const corrections: CanvasWriteCorrection[] = [];
  const afterById = new Map(after.map((item) => [item.id, item]));
  const beforeTitleIds = new Set(before.filter(isScreenTitleFrameItem).map((item) => item.id));
  const createdTitle = after.some((item) => isScreenTitleFrameItem(item) && !beforeTitleIds.has(item.id));

  for (const raw of proposal.items || []) {
    const id = itemId(raw);
    const frame = readFrame(raw);
    if (frame != null) {
      const illegal = frame !== 'panel' && frame !== 'bare';
      const landed = id ? afterById.get(id) : undefined;
      const landedFrame = landed && isScreenWidgetItem(landed)
        ? landed.valueConfig.appearance?.frame
        : undefined;
      // 没有编号时页面对不上这次新图表，不把合法边框报成没落上。
      if (illegal || (id !== '' && landedFrame !== frame)) {
        corrections.push({
          ...(id ? { i: id } : {}),
          ...((raw.title || raw.name) ? { name: raw.title || raw.name } : {}),
          field: 'valueConfig.appearance.frame',
          values: [...FRAME_VALUES],
        });
      }
    }
    if (raw.kind === 'titleFrame') {
      const landed = id ? afterById.get(id) : undefined;
      const matched = id
        ? Boolean(landed && isScreenTitleFrameItem(landed))
        : createdTitle;
      if (!matched) {
        corrections.push({
          field: 'kind',
          values: ['titleFrame'],
          ...(typeof raw.content === 'string' ? { name: raw.content } : {}),
        });
      }
    }
  }

  const decorations = proposal.decorations;
  if (decorations && (decorations.showTitle != null || typeof decorations.title === 'string') && !createdTitle) {
    corrections.push({
      field: 'kind',
      values: ['titleFrame'],
      ...(typeof decorations.title === 'string' ? { name: decorations.title } : {}),
    });
  }
  return corrections;
};
