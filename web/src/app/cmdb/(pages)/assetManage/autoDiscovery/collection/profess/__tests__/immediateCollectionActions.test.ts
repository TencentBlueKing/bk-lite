import { describe, expect, it } from 'vitest';

import { collectionActions } from '../immediateCollectionActions';

const row = {
  modelId: 'mysql',
  enabled: true,
  testing: false,
  collecting: false,
};

describe('immediate collection actions', () => {
  it('hides immediate collect on a kubernetes row', () => {
    const actions = collectionActions({ ...row, modelId: 'k8s' });

    expect(actions.showCollectNow).toBe(false);
  });

  it('keeps immediate collect clickable when periodic collection is paused', () => {
    expect(collectionActions({ ...row, enabled: false }).collectNowEnabled).toBe(true);
    expect(collectionActions({ ...row, testing: true }).collectNowEnabled).toBe(false);
  });

  it('keeps immediate collect clickable while a run is open and blocks a new test', () => {
    const actions = collectionActions({ ...row, collecting: true });

    expect(actions.testEnabled).toBe(false);
    expect(actions.viewEnabled).toBe(true);
    expect(actions.collectNowEnabled).toBe(true);
    expect(actions.editEnabled).toBe(false);
  });

  it('allows edit when no run is open', () => {
    expect(collectionActions(row).editEnabled).toBe(true);
  });
});
