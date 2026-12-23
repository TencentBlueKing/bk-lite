// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { triggerBlobDownload } from '../downloadBlob';

describe('triggerBlobDownload', () => {
  const events: string[] = [];
  const createObjectURL = vi.fn(() => { events.push('url'); return 'blob:test'; });
  const revokeObjectURL = vi.fn(() => { events.push('revoke'); });

  beforeEach(() => {
    events.length = 0;
    vi.stubGlobal('URL', { ...URL, createObjectURL, revokeObjectURL });
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function () {
      events.push(`click:${this.download}:${Boolean(this.parentNode)}`);
    });
  });

  afterEach(() => {
    document.body.replaceChildren();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    createObjectURL.mockClear();
    revokeObjectURL.mockClear();
  });

  it.each([
    ['detached', false],
    ['remove', true],
    ['removeChild', true],
    ['setAttribute', true],
  ] as const)('preserves the %s download lifecycle', (mode, attached) => {
    const blob = new Blob(['x']);
    const setAttribute = vi.spyOn(HTMLAnchorElement.prototype, 'setAttribute');
    triggerBlobDownload(blob, () => { events.push('filename'); return 'report.csv'; }, mode);
    if (mode === 'setAttribute') expect(setAttribute).toHaveBeenCalledWith('download', 'report.csv');
    expect(createObjectURL).toHaveBeenCalledWith(blob);
    expect(events).toEqual(['url', 'filename', `click:report.csv:${attached}`, 'revoke']);
    expect(document.body.querySelector('a')).toBeNull();
  });

  it('stops at click failure without cleaning up in the legacy simple flow', () => {
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => { throw new Error('blocked'); });
    expect(() => triggerBlobDownload(new Blob(['x']), 'report.csv', 'remove')).toThrow('blocked');
    expect(document.body.querySelector('a')).not.toBeNull();
    expect(revokeObjectURL).not.toHaveBeenCalled();
  });
});
