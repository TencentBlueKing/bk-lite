import { describe, expect, it } from 'vitest';
import {
  STANDARD_EMPTY_IMAGE_DEFAULT,
  STANDARD_EMPTY_IMAGE_MAX,
  STANDARD_EMPTY_IMAGE_MIN,
  resolveStandardEmptyImageHeight,
} from '../resolveImageHeight';

describe('resolveStandardEmptyImageHeight', () => {
  it('uses the default graphic before the container is measured', () => {
    expect(resolveStandardEmptyImageHeight(0, 0)).toBe(STANDARD_EMPTY_IMAGE_DEFAULT);
  });

  it('caps the graphic in a large pane', () => {
    expect(resolveStandardEmptyImageHeight(960, 640)).toBe(STANDARD_EMPTY_IMAGE_MAX);
  });

  it('shrinks the graphic in a short or narrow pane', () => {
    expect(resolveStandardEmptyImageHeight(720, 180)).toBe(48);
    expect(resolveStandardEmptyImageHeight(200, 480)).toBe(48);
  });

  it('never drops below the standard minimum', () => {
    expect(resolveStandardEmptyImageHeight(80, 60)).toBe(STANDARD_EMPTY_IMAGE_MIN);
  });
});
