export interface CollectionActionInput {
  modelId: string;
  taskType?: string;
  enabled: boolean;
  syncStatus?: string;
  testing: boolean;
  collecting: boolean;
}

export interface CollectionActions {
  showCollectNow: boolean;
  collectNowEnabled: boolean;
  testEnabled: boolean;
  viewEnabled: boolean;
  syncLabel: string;
}

const SYNC_LABELS: Record<string, string> = {
  '': '—',
  pending: '待同步',
  running: '正在同步',
  success: '成功',
  failed: '失败',
};

function isKubernetes(input: CollectionActionInput) {
  return input.modelId === 'k8s' || input.modelId === 'k8s_cluster' || input.taskType === 'k8s';
}

export function collectionActions(input: CollectionActionInput): CollectionActions {
  const kubernetes = isKubernetes(input);
  return {
    showCollectNow: !kubernetes,
    collectNowEnabled: !kubernetes && input.enabled && !input.testing,
    testEnabled: !input.testing && !input.collecting,
    viewEnabled: true,
    syncLabel: kubernetes ? '—' : SYNC_LABELS[input.syncStatus || ''] || '—',
  };
}
