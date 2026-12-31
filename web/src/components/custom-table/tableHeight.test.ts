import { describe, expect, it } from 'vitest';
import {
  resolveTableDimensions,
  shouldCopyParentHeight,
  tablePaginationControlHeight,
} from './tableHeight';

describe('tablePaginationControlHeight', () => {
  it('keeps small and middle pager controls at 26px', () => {
    expect(tablePaginationControlHeight('small')).toBe(26);
    expect(tablePaginationControlHeight('middle')).toBe(26);
    expect(tablePaginationControlHeight('large')).toBe(32);
  });
});

describe('resolveTableDimensions', () => {
  it('viewport calc taller than the drawer parent overflows the body', () => {
    const dimensions = resolveTableDimensions({
      scrollY: 'calc(100vh - 280px)',
      viewportHeight: 900,
      parentHeight: 480,
      size: 'middle',
      hasPagination: true,
    });
    expect(dimensions.containerHeight).toBeGreaterThan(480);
  });

  it('does not lock a viewport-tall body when scroll.y is auto', () => {
    expect(resolveTableDimensions({
      scrollY: 'auto',
      viewportHeight: 900,
      parentHeight: 720,
      size: 'middle',
      hasPagination: true,
    })).toEqual({
      tableHeight: undefined,
      containerHeight: undefined,
    });
  });


  it('does not lock height when pagination is absent and scroll.y is omitted', () => {
    expect(resolveTableDimensions({
      scrollY: undefined,
      viewportHeight: 900,
      parentHeight: 226,
      size: 'small',
      hasPagination: false,
    })).toEqual({
      tableHeight: undefined,
      containerHeight: undefined,
    });
  });

  it('gives the shorter middle header back to the body so the outer box stays', () => {
    const dimensions = resolveTableDimensions({
      scrollY: 320,
      viewportHeight: 900,
      parentHeight: 720,
      size: 'middle',
      hasPagination: true,
    });
    expect(dimensions.tableHeight).toBe(342);
    expect(dimensions.containerHeight).toBe(320 + 55 + 35);
  });

  it('keeps a viewport-sized middle table on the same outer height', () => {
    const dimensions = resolveTableDimensions({
      scrollY: 'calc(100vh - 280px)',
      viewportHeight: 900,
      parentHeight: 480,
      size: 'middle',
      hasPagination: true,
    });
    expect(dimensions.tableHeight).toBe(642);
    expect(dimensions.containerHeight).toBe(710);
  });

  it('keeps an unpaginated middle viewport table on the pre-density outer box', () => {
    const viewportHeight = 840;
    const dimensions = resolveTableDimensions({
      scrollY: 'calc(100vh - 450px)',
      viewportHeight,
      parentHeight: 0,
      size: 'middle',
      hasPagination: false,
    });
    expect(dimensions.tableHeight).toBe(412);
    expect(viewportHeight - (dimensions.tableHeight ?? 0)).toBe(428);
    expect(dimensions.containerHeight).toBe(445);
  });

  it('keeps an unpaginated small viewport table on the pre-density outer box', () => {
    const viewportHeight = 800;
    const dimensions = resolveTableDimensions({
      scrollY: 'calc(100vh - 430px)',
      viewportHeight,
      parentHeight: 0,
      size: 'small',
      hasPagination: false,
    });
    expect(dimensions.tableHeight).toBe(386);
    expect(viewportHeight - (dimensions.tableHeight ?? 0)).toBe(414);
    expect(dimensions.containerHeight).toBe(417);
  });

  it('fills the parent with the shorter middle header and does not shrink the container', () => {
    expect(resolveTableDimensions({
      scrollY: undefined,
      viewportHeight: 900,
      parentHeight: 400,
      size: 'middle',
      hasPagination: true,
    })).toEqual({
      tableHeight: 400 - 33 - 35,
      containerHeight: 400,
    });
  });

  it('does not raise a measured numeric body height to the 160 floor', () => {
    expect(resolveTableDimensions({
      scrollY: 100,
      viewportHeight: 900,
      parentHeight: 180,
      size: 'small',
      hasPagination: false,
    })).toEqual({
      tableHeight: 116,
      containerHeight: 147,
    });
  });

  it('still raises a short pixel string so existing viewport estimates keep a usable body', () => {
    expect(resolveTableDimensions({
      scrollY: '80px',
      viewportHeight: 900,
      parentHeight: 180,
      size: 'small',
      hasPagination: false,
    }).tableHeight).toBe(176);
  });

  it('adds the middle header savings after the short-string floor without growing the box', () => {
    const dimensions = resolveTableDimensions({
      scrollY: '80px',
      viewportHeight: 900,
      parentHeight: 180,
      size: 'middle',
      hasPagination: false,
    });
    expect(dimensions.tableHeight).toBe(182);
    expect(dimensions.containerHeight).toBe(160 + 55);
  });

  it('gives small and middle a shorter pager slot than large', () => {
    const shared = {
      scrollY: undefined as undefined,
      viewportHeight: 900,
      parentHeight: 400,
      hasPagination: true,
    };
    expect(resolveTableDimensions({ ...shared, size: 'small' }).tableHeight).toBe(400 - 31 - 35);
    expect(resolveTableDimensions({ ...shared, size: 'large' }).tableHeight).toBe(400 - 41 - 41);
  });

  it('does not copy a content-sized parent that already matches its children', () => {
    expect(shouldCopyParentHeight({
      scrollY: undefined,
      hasPagination: true,
      flexGrow: 0,
      slack: 2,
      locked: false,
      suppressed: false,
    })).toBe(false);
  });

  it('keeps copying a flex slot and an already imposed parent height', () => {
    expect(shouldCopyParentHeight({
      scrollY: undefined,
      hasPagination: true,
      flexGrow: 1,
      slack: 0,
      locked: false,
      suppressed: false,
    })).toBe(true);
    expect(shouldCopyParentHeight({
      scrollY: undefined,
      hasPagination: true,
      flexGrow: 0,
      slack: 240,
      locked: false,
      suppressed: false,
    })).toBe(true);
  });

  it('copies a height-limited parent once its rows overflow it', () => {
    expect(shouldCopyParentHeight({
      scrollY: undefined,
      hasPagination: true,
      flexGrow: 0,
      slack: -729,
      locked: false,
      suppressed: false,
    })).toBe(true);
  });

  it('copies when a filled table overflows a height-limited parent', () => {
    expect(shouldCopyParentHeight({
      scrollY: undefined,
      hasPagination: true,
      flexGrow: 0,
      slack: 0,
      overflow: 729,
      locked: false,
      suppressed: false,
    })).toBe(true);
  });

  it('does not treat a one-pixel measurement miss as an imposed parent', () => {
    expect(shouldCopyParentHeight({
      scrollY: undefined,
      hasPagination: true,
      flexGrow: 0,
      slack: -2,
      locked: false,
      suppressed: false,
    })).toBe(false);
  });

  it('stops copying after a parent grew, and ignores an explicit scroll.y', () => {
    expect(shouldCopyParentHeight({
      scrollY: undefined,
      hasPagination: true,
      flexGrow: 1,
      slack: 400,
      locked: true,
      suppressed: true,
    })).toBe(false);
    expect(shouldCopyParentHeight({
      scrollY: 'auto',
      hasPagination: true,
      flexGrow: 0,
      slack: 0,
      locked: false,
      suppressed: false,
    })).toBe(false);
  });

  it('does not feed a content-sized parent when the table hugs its rows', () => {
    const siblingHeight = 42;
    let parentHeight = 200;
    for (let step = 0; step < 5; step += 1) {
      const dimensions = resolveTableDimensions({
        scrollY: 'auto',
        viewportHeight: 900,
        parentHeight,
        size: 'middle',
        hasPagination: true,
      });
      expect(dimensions.containerHeight).toBeUndefined();
      parentHeight = siblingHeight + (dimensions.containerHeight ?? 120);
    }
    expect(parentHeight).toBe(siblingHeight + 120);
  });

  it('grows when a paginated table copies the height of a content-sized parent', () => {
    const siblingHeight = 42;
    let parentHeight = 200;
    for (let step = 0; step < 5; step += 1) {
      const dimensions = resolveTableDimensions({
        scrollY: undefined,
        viewportHeight: 900,
        parentHeight,
        size: 'middle',
        hasPagination: true,
      });
      parentHeight = siblingHeight + (dimensions.containerHeight ?? 0);
    }
    expect(parentHeight).toBeGreaterThan(400);
  });

  it('leaves an unpaginated table unconstrained when scroll.y is omitted', () => {
    expect(resolveTableDimensions({
      scrollY: undefined,
      viewportHeight: 900,
      parentHeight: 400,
      size: 'small',
      hasPagination: false,
    })).toEqual({
      tableHeight: undefined,
      containerHeight: undefined,
    });
  });
});
