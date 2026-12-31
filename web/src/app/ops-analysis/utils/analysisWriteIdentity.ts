/**
 * 画布写入身份。页面用本轮回合、修订号和会话代次拒绝迟到结果。
 * 提案编号只防止同一动作被应用两次。
 */

export interface AnalysisWriteIdentity {
  taskSeq?: number;
  proposalId?: string;
  requestTurn?: number;
  baseRevision?: number;
  sessionEpoch?: string;
}

export interface CanvasIdentitySnapshot {
  canvasRevision: number;
  sessionEpoch: string;
  requestTurn: number;
  acceptedTaskSeq: number;
}

let localTurn = 0;

export const bumpAnalysisTurn = () => {
  localTurn += 1;
  return localTurn;
};

export const currentAnalysisTurn = () => localTurn;

export const resetAnalysisTurnForTests = () => {
  localTurn = 0;
};

const newEpoch = () => (
  typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `epoch-${Date.now()}-${Math.random().toString(16).slice(2)}`
);

export const createCanvasIdentity = () => {
  let sessionEpoch = newEpoch();
  let canvasRevision = 0;
  // 服务端任务编号只在对话内递增，新对话可以从 1 重新开始。
  let accepted: { turn: number; seq: number } | undefined;
  const acceptedTaskSeq = () => accepted?.turn === localTurn ? accepted.seq : 0;
  const appliedProposalIds = new Set<string>();
  let revisionArmed = false;

  return {
    snapshot(): CanvasIdentitySnapshot {
      return {
        canvasRevision,
        sessionEpoch,
        requestTurn: localTurn,
        acceptedTaskSeq: acceptedTaskSeq(),
      };
    },
    armRevision() {
      revisionArmed = true;
    },
    bumpRevision() {
      if (!revisionArmed) {
        revisionArmed = true;
        return;
      }
      canvasRevision += 1;
    },
    remount() {
      sessionEpoch = newEpoch();
      canvasRevision = 0;
      accepted = undefined;
      appliedProposalIds.clear();
      revisionArmed = false;
      bumpAnalysisTurn();
    },
    readIdentity(value: Record<string, unknown> | null | undefined): AnalysisWriteIdentity {
      if (!value) return {};
      return {
        taskSeq: typeof value.taskSeq === 'number' && Number.isFinite(value.taskSeq) ? value.taskSeq : undefined,
        proposalId: typeof value.proposalId === 'string' && value.proposalId ? value.proposalId : undefined,
        requestTurn: typeof value.requestTurn === 'number' && Number.isFinite(value.requestTurn) ? value.requestTurn : undefined,
        baseRevision: typeof value.baseRevision === 'number' && Number.isFinite(value.baseRevision)
          ? value.baseRevision
          : undefined,
        sessionEpoch: typeof value.sessionEpoch === 'string' && value.sessionEpoch ? value.sessionEpoch : undefined,
      };
    },
    accept(identity: AnalysisWriteIdentity) {
      if (
        identity.taskSeq == null
        || !identity.proposalId
        || identity.requestTurn == null
        || identity.baseRevision == null
        || !identity.sessionEpoch
      ) {
        return false;
      }
      if (identity.requestTurn !== localTurn) return false;
      if (identity.sessionEpoch !== sessionEpoch) return false;
      if (identity.baseRevision !== canvasRevision) return false;
      if (identity.taskSeq < acceptedTaskSeq()) return false;
      if (appliedProposalIds.has(identity.proposalId)) return false;
      return true;
    },
    markApplied(identity: AnalysisWriteIdentity) {
      if (identity.proposalId) appliedProposalIds.add(identity.proposalId);
      if (identity.requestTurn === localTurn && identity.taskSeq != null && identity.taskSeq > acceptedTaskSeq()) {
        accepted = { turn: localTurn, seq: identity.taskSeq };
      }
    },
  };
};

export type CanvasIdentity = ReturnType<typeof createCanvasIdentity>;
