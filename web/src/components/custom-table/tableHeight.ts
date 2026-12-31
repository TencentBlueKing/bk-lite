export const MIN_TABLE_BODY_HEIGHT = 160;

// 父级比子元素高出这么多，说明高度是外面给定的，而不是被内容撑开的。
const IMPOSED_PARENT_SLACK_PX = 8;

type TableSize = 'small' | 'middle' | 'large';

interface ResolveTableDimensionsOptions {
  measuredScrollY?: boolean;
  scrollY: number | string | undefined;
  viewportHeight: number;
  parentHeight: number;
  size: TableSize;
  hasPagination: boolean;
}

interface TableDimensions {
  tableHeight: number | undefined;
  containerHeight: number | undefined;
}

// 表头含 1px 底边。small 31，middle 33，large 41。
const TABLE_HEADER_HEIGHT: Record<TableSize, number> = {
  small: 31,
  middle: 33,
  large: 41,
};

// 既有页面按收紧前的表头扣过视口（middle 55、small 47）。差额补进表体，外框高度不变。
const TABLE_HEADER_BOX: Record<TableSize, number> = {
  small: 47,
  middle: 55,
  large: 63,
};

// small、middle 的页码和「条/页」高 26。large 保持 32。槽再加上面 8、下面 1。
const PAGER_CONTROL_HEIGHT: Record<TableSize, number> = {
  small: 26,
  middle: 26,
  large: 32,
};
const PAGER_GAP_ABOVE = 8;
const PAGER_GAP_BELOW = 1;

export const tablePaginationControlHeight = (size: TableSize): number =>
  PAGER_CONTROL_HEIGHT[size];

const paginationSlotHeight = (size: TableSize): number =>
  PAGER_CONTROL_HEIGHT[size] + PAGER_GAP_ABOVE + PAGER_GAP_BELOW;

const parseScrollY = (
  value: number | string,
  viewportHeight: number
): number | undefined => {
  if (typeof value === 'number') return value;

  let total = 0;
  let matched = false;
  const calcRegex = /([-+]?)\s*(\d*\.?\d+)(vh|px)/g;
  let match: RegExpExecArray | null;

  while ((match = calcRegex.exec(value)) !== null) {
    matched = true;
    const sign = match[1] || '+';
    const number = Number.parseFloat(match[2]);
    const result = match[3] === 'vh' ? (number / 100) * viewportHeight : number;
    total += sign === '-' ? -result : result;
  }

  return matched ? total : undefined;
};

export const resolveTableDimensions = ({
  measuredScrollY = false,
  scrollY,
  viewportHeight,
  parentHeight,
  size,
  hasPagination,
}: ResolveTableDimensionsOptions): TableDimensions => {
  const headerHeight = TABLE_HEADER_HEIGHT[size];
  const paginationHeight = hasPagination ? paginationSlotHeight(size) : 0;
  const fixedHeight = headerHeight + paginationHeight;
  const bodyExtra = measuredScrollY ? 0 : TABLE_HEADER_BOX[size] - headerHeight;

  if (scrollY === 'auto') {
    return { tableHeight: undefined, containerHeight: undefined };
  }

  if (scrollY !== undefined && scrollY !== null) {
    const parsedHeight = parseScrollY(scrollY, viewportHeight);
    if (parsedHeight === undefined) {
      return { tableHeight: undefined, containerHeight: undefined };
    }

    // 数字是调用方按父容器量好的表体高度。再抬到 160 会让矮卡片里的
    // 滚动容器高出 overflow:hidden 的父级，滚动条落到可见区域外面。
    // vh/px 字符串仍保留下限，避免把历史的视口估算收成一条缝。
    // bodyExtra 只补回变矮的表头，外框仍是「调用方表体 + 旧表头 + 分页」。
    const tableHeight = typeof scrollY === 'number'
      ? Math.max(0, parsedHeight + bodyExtra)
      : Math.max(MIN_TABLE_BODY_HEIGHT, parsedHeight) + bodyExtra;
    return {
      tableHeight,
      containerHeight: tableHeight + fixedHeight,
    };
  }

  // 无分页且省略 scroll.y 时按内容撑开。短表父级往往只有表头高，回填会把表体锁成 0。
  if (!hasPagination) {
    return { tableHeight: undefined, containerHeight: undefined };
  }

  if (parentHeight <= 0) {
    return { tableHeight: undefined, containerHeight: undefined };
  }

  return {
    tableHeight: Math.max(0, parentHeight - fixedHeight),
    containerHeight: parentHeight,
  };
};

interface ParentHeightCopyInput {
  scrollY: number | string | undefined | null;
  hasPagination: boolean;
  flexGrow: number;
  slack: number;
  overflow?: number;
  locked: boolean;
  suppressed: boolean;
}

// 带分页且没写 scroll.y 时，表格会把高度设成父级 clientHeight。
// 父级若按内容撑开，这次赋值会把标题、内边距再算进去，下一帧父级更高，滚动条一直往下长。
// 表格自己是 h-full 时，子元素高度会跟着父级走，slack 接近 0；这时要看父级或表格有没有被内容撑出滚动高度。
export const shouldCopyParentHeight = ({
  scrollY,
  hasPagination,
  flexGrow,
  slack,
  overflow = 0,
  locked,
  suppressed,
}: ParentHeightCopyInput): boolean => {
  if (suppressed || !hasPagination) return false;
  if (scrollY !== undefined && scrollY !== null) return false;
  if (locked || flexGrow > 0) return true;
  return slack >= IMPOSED_PARENT_SLACK_PX
    || slack <= -IMPOSED_PARENT_SLACK_PX
    || overflow >= IMPOSED_PARENT_SLACK_PX;
};

const readPx = (value: string): number => {
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) ? parsed : 0;
};

export const measureParentContentSlack = (parent: HTMLElement): number => {
  const style = getComputedStyle(parent);
  const contentBox = parent.clientHeight - readPx(style.paddingTop) - readPx(style.paddingBottom);
  const children = Array.from(parent.children);
  let used = 0;
  for (const node of children) {
    if (!(node instanceof HTMLElement)) continue;
    const childStyle = getComputedStyle(node);
    used += node.offsetHeight + readPx(childStyle.marginTop) + readPx(childStyle.marginBottom);
  }
  const rowGap = readPx(style.rowGap);
  if (rowGap > 0 && children.length > 1) {
    used += rowGap * (children.length - 1);
  }
  return contentBox - used;
};

export const measureHeightOverflow = (element: HTMLElement): number =>
  element.scrollHeight - element.clientHeight;

export const createRafScheduler = (
  callback: () => void,
  requestFrame: (callback: FrameRequestCallback) => number,
  cancelFrame: (frameId: number) => void
) => {
  let frameId: number | undefined;

  const cancel = () => {
    if (frameId === undefined) return;
    cancelFrame(frameId);
    frameId = undefined;
  };

  const schedule = () => {
    cancel();
    frameId = requestFrame(() => {
      frameId = undefined;
      callback();
    });
  };

  return { schedule, cancel };
};
