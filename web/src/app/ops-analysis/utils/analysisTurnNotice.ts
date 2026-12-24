/**
 * 对话回执和页面共用的本轮结果。核对和跳过留在对话里，页面不为此弹提示。
 */

export type AnalysisSurface = 'dashboard' | 'screen';

export interface AnalysisTurnMessage {
  key: string;
}

export interface AnalysisTurnPresentation {
  write: boolean;
  proposalId?: string;
  taskSeq?: number;
  messages: AnalysisTurnMessage[];
}

export interface CanvasWriteCorrection {
  field: string;
  values: string[];
  i?: string;
  name?: string;
}

export interface CanvasWriteReceipt {
  proposalId: string;
  outcome: 'applied' | 'partial' | 'noop' | 'refused';
  corrections?: CanvasWriteCorrection[];
  appliedIds?: Array<{ submittedId?: string; appliedId: string }>;
}

type CanvasId = string | number | undefined;

// 仪表盘核对合成图会等待查询。迟到的查询不能覆盖下一轮或换页后的结果。
export const createCanvasWrites = () => {
  let generation = 0;
  let last: { id: CanvasId; receipt: CanvasWriteReceipt } | undefined;
  return {
    begin(id: CanvasId, proposalId?: string) {
      const ticket = ++generation;
      const isCurrent = () => ticket === generation;
      return {
        isCurrent,
        finish(
          outcome: CanvasWriteReceipt['outcome'],
          corrections?: CanvasWriteCorrection[],
          appliedIds?: CanvasWriteReceipt['appliedIds'],
        ) {
          if (!isCurrent() || !proposalId || id == null) return;
          const previous = last && last.id === id ? last.receipt : undefined;
          if (
            previous
            && previous.proposalId === proposalId
            && previous.outcome !== 'refused'
            && outcome === 'refused'
          ) {
            return;
          }
          last = {
            id,
            receipt: {
              proposalId,
              outcome,
              ...(corrections?.length ? { corrections } : {}),
              ...(appliedIds?.length ? { appliedIds } : {}),
            },
          };
        },
      };
    },
    read(id: CanvasId) {
      return last && last.id === id ? last.receipt : undefined;
    },
    clear() {
      generation++;
      last = undefined;
    },
  };
};

const isRecord = (value: unknown): value is Record<string, unknown> => (
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)
);

const readPayload = (content: string): Record<string, unknown> | null => {
  try {
    const parsed = JSON.parse(content);
    if (!isRecord(parsed)) return null;
    if (parsed.success === false) return { ...(isRecord(parsed.data) ? parsed.data : parsed), ok: false };
    return isRecord(parsed.data) ? parsed.data : parsed;
  } catch {
    return null;
  }
};

const readTurn = (payload: Record<string, unknown> | null) => {
  if (!payload || !isRecord(payload.turn)) return null;
  const turn = payload.turn;
  return {
    outcome: typeof turn.outcome === 'string' ? turn.outcome : '',
    review: typeof turn.review === 'string' ? turn.review : '',
    proposalId: typeof turn.proposalId === 'string' ? turn.proposalId : undefined,
    taskSeq: typeof turn.taskSeq === 'number' ? turn.taskSeq : undefined,
    surface: turn.surface,
  };
};

export const presentAnalysisTurn = (
  content: string,
  options: { locked: boolean; surface: AnalysisSurface },
): AnalysisTurnPresentation => {
  const payload = readPayload(content);
  const turn = readTurn(payload);
  const messages: AnalysisTurnMessage[] = [];
  const proposalId = turn?.proposalId;
  const taskSeq = turn?.taskSeq;
  if (options.locked) {
    return { write: false, messages, proposalId, taskSeq };
  }
  const refused = !payload || payload.ok === false || (turn && (
    (turn.surface != null && turn.surface !== options.surface)
    || !['prepared', 'applied', 'partial'].includes(turn.outcome)
    || (turn.outcome === 'prepared' && !proposalId)
  ));
  if (refused) {
    return { write: false, messages, proposalId, taskSeq };
  }
  return { write: true, messages, proposalId, taskSeq };
};
