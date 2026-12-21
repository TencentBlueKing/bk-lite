export interface CollectionActionInput {
  modelId: string;
  taskType?: string;
  enabled: boolean;
  testing: boolean;
  collecting: boolean;
}

export interface CollectionActions {
  showCollectNow: boolean;
  collectNowEnabled: boolean;
  testEnabled: boolean;
  viewEnabled: boolean;
  editEnabled: boolean;
}

function isKubernetes(input: CollectionActionInput) {
  return input.modelId === 'k8s' || input.modelId === 'k8s_cluster' || input.taskType === 'k8s';
}

export function collectionActions(input: CollectionActionInput): CollectionActions {
  const kubernetes = isKubernetes(input);
  return {
    showCollectNow: !kubernetes,
    collectNowEnabled: !kubernetes && !input.testing,
    testEnabled: !input.testing && !input.collecting,
    viewEnabled: true,
    editEnabled: !input.collecting,
  };
}
