import { describe, expect, it } from 'vitest';

import { collectionActions } from '../immediateCollectionActions';

const row = {
  modelId: 'mysql',
  enabled: true,
  syncStatus: '',
  testing: false,
  collecting: false,
};

describe('immediate collection actions', () => {
  it('hides immediate collect on a kubernetes row and keeps the sync mark empty', () => {
    const actions = collectionActions({ ...row, modelId: 'k8s', syncStatus: 'pending' });

    expect(actions.showCollectNow).toBe(false);
    expect(actions.syncLabel).toBe('—');
  });

  it('disables immediate collect when the task is closed or a test is running', () => {
    expect(collectionActions({ ...row, enabled: false }).collectNowEnabled).toBe(false);
    expect(collectionActions({ ...row, testing: true }).collectNowEnabled).toBe(false);
  });

  it('keeps immediate collect clickable while a run is open and blocks a new test', () => {
    const actions = collectionActions({ ...row, collecting: true });

    expect(actions.testEnabled).toBe(false);
    expect(actions.viewEnabled).toBe(true);
    expect(actions.collectNowEnabled).toBe(true);
  });

  it('names pending as 待同步 and an empty status as —', () => {
    expect(collectionActions({ ...row, syncStatus: 'pending' }).syncLabel).toBe('待同步');
    expect(collectionActions(row).syncLabel).toBe('—');
  });
});
