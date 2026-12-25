// @vitest-environment jsdom

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  triggerBlobDownload,
  triggerDetachedBlobDownload,
} from '../downloadBlob';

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
    ['detached', false, triggerDetachedBlobDownload],
    ['attached', true, triggerBlobDownload],
  ] as const)('preserves the %s download lifecycle', (_mode, attached, download) => {
    const blob = new Blob(['x']);
    download(blob, () => { events.push('filename'); return 'report.csv'; });
    expect(createObjectURL).toHaveBeenCalledWith(blob);
    expect(events).toEqual(['url', 'filename', `click:report.csv:${attached}`, 'revoke']);
    expect(document.body.querySelector('a')).toBeNull();
  });

  it.each([triggerBlobDownload, triggerDetachedBlobDownload])('stops at click failure without cleaning up', (download) => {
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => { throw new Error('blocked'); });
    expect(() => download(new Blob(['x']), 'report.csv')).toThrow('blocked');
    expect(Boolean(document.body.querySelector('a'))).toBe(download === triggerBlobDownload);
    expect(revokeObjectURL).not.toHaveBeenCalled();
  });

  it('stops at removal failure without releasing the URL', () => {
    const failure = new Error('remove failed');
    vi.spyOn(HTMLAnchorElement.prototype, 'remove').mockImplementation(() => { throw failure; });
    expect(() => triggerBlobDownload(new Blob(['x']), 'report.csv')).toThrow(failure);
    expect(events).toEqual(['url', 'click:report.csv:true']);
    expect(revokeObjectURL).not.toHaveBeenCalled();
  });
});
