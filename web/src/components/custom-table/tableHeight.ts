export const MIN_TABLE_BODY_HEIGHT = 160;

type TableSize = 'small' | 'middle' | 'large';

interface ResolveTableDimensionsOptions {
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

// 行框 22px，再加 1px 底边。表头比单元格多 1px 上下：small、middle 7，large 11。
const TABLE_HEADER_HEIGHT: Record<TableSize, number> = {
  small: 37,
  middle: 37,
  large: 45,
};

// 既有页面按收紧前的表头扣过视口（middle 55、small 47）。差额补进表体，外框高度不变。
const TABLE_HEADER_BOX: Record<TableSize, number> = {
  small: 47,
  middle: 55,
  large: 63,
};

// small、middle 的页码和「条/页」高 28。large 保持 32。槽再加上面 8、下面 1。
const PAGER_CONTROL_HEIGHT: Record<TableSize, number> = {
  small: 28,
  middle: 28,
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
  scrollY,
  viewportHeight,
  parentHeight,
  size,
  hasPagination,
}: ResolveTableDimensionsOptions): TableDimensions => {
  const headerHeight = TABLE_HEADER_HEIGHT[size];
  const paginationHeight = hasPagination ? paginationSlotHeight(size) : 0;
  const fixedHeight = headerHeight + paginationHeight;
  const bodyExtra = TABLE_HEADER_BOX[size] - headerHeight;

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
