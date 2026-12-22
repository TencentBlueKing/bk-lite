export interface DiffRow {
  key: string;
  leftNumber: number | null;
  rightNumber: number | null;
  leftText: string;
  rightText: string;
  status: 'same' | 'changed' | 'added' | 'removed';
}

export interface DiffSegment {
  text: string;
  changed: boolean;
}

export interface AlignedDiffResult {
  kind: 'aligned';
  rows: DiffRow[];
}

export interface OverBudgetDiffResult {
  kind: 'over_budget';
  cellCount: number;
  maxCells: number;
}

export type SideBySideDiffResult = AlignedDiffResult | OverBudgetDiffResult;

// 页面入口真实文案：菜单「资产」→「配置文件」；页头「配置文件列表」；按钮「与上版本对比」；抽屉「版本对比」。
export const MAX_DIFF_LCS_CELLS = 1_000_000;

export const buildSideBySideDiffRows = (
  leftContent: string,
  rightContent: string
): SideBySideDiffResult => {
  const leftLines = leftContent.split(/\r?\n/);
  const rightLines = rightContent.split(/\r?\n/);
  const leftLength = leftLines.length;
  const rightLength = rightLines.length;
  const cellCount = (leftLength + 1) * (rightLength + 1);
  if (cellCount > MAX_DIFF_LCS_CELLS) {
    return {
      kind: 'over_budget',
      cellCount,
      maxCells: MAX_DIFF_LCS_CELLS,
    };
  }
  const dp = Array.from({ length: leftLength + 1 }, () => Array(rightLength + 1).fill(0));

  for (let leftIndex = leftLength - 1; leftIndex >= 0; leftIndex -= 1) {
    for (let rightIndex = rightLength - 1; rightIndex >= 0; rightIndex -= 1) {
      if (leftLines[leftIndex] === rightLines[rightIndex]) {
        dp[leftIndex][rightIndex] = dp[leftIndex + 1][rightIndex + 1] + 1;
      } else {
        dp[leftIndex][rightIndex] = Math.max(dp[leftIndex + 1][rightIndex], dp[leftIndex][rightIndex + 1]);
      }
    }
  }

  const nextStatus = (left: number, right: number): DiffRow['status'] => {
    if (left === leftLength) return 'added';
    if (right === rightLength) return 'removed';
    if (leftLines[left] === rightLines[right]) return 'same';

    // 两个方向的最长公共子序列等长时，保持原有的同行修改对齐。
    const skipLeft = dp[left + 1][right];
    const skipRight = dp[left][right + 1];
    if (skipLeft === skipRight) return 'changed';
    return skipLeft > skipRight ? 'removed' : 'added';
  };

  const rows: DiffRow[] = [];
  let left = 0;
  let right = 0;
  while (left < leftLength || right < rightLength) {
    const status = nextStatus(left, right);
    const takeLeft = status !== 'added';
    const takeRight = status !== 'removed';
    let key = `${left}-${right}`;
    if (status === 'removed') key = `${left}-left${right === rightLength ? '-tail' : ''}`;
    if (status === 'added') key = `${right}-right${left === leftLength ? '-tail' : ''}`;

    rows.push({
      key,
      leftNumber: takeLeft ? left + 1 : null,
      rightNumber: takeRight ? right + 1 : null,
      leftText: takeLeft ? leftLines[left] : '',
      rightText: takeRight ? rightLines[right] : '',
      status,
    });
    if (takeLeft) left += 1;
    if (takeRight) right += 1;
  }

  return { kind: 'aligned', rows };
};

export const getDiffAccentClassName = (status: DiffRow['status'], side: 'left' | 'right') => {
  if (status === 'changed') return 'border-l-2 border-l-amber-400';
  if (status === 'added' && side === 'right') return 'border-l-2 border-l-emerald-400';
  if (status === 'removed' && side === 'left') return 'border-l-2 border-l-rose-400';
  return 'border-l-2 border-l-transparent';
};

export const buildInlineSegments = (leftText: string, rightText: string) => {
  if (leftText === rightText) {
    return {
      left: [{ text: leftText, changed: false }],
      right: [{ text: rightText, changed: false }],
    };
  }

  let prefixLength = 0;
  const maxPrefixLength = Math.min(leftText.length, rightText.length);
  while (prefixLength < maxPrefixLength && leftText[prefixLength] === rightText[prefixLength]) {
    prefixLength += 1;
  }

  let leftSuffixLength = leftText.length - 1;
  let rightSuffixLength = rightText.length - 1;
  while (
    leftSuffixLength >= prefixLength &&
    rightSuffixLength >= prefixLength &&
    leftText[leftSuffixLength] === rightText[rightSuffixLength]
  ) {
    leftSuffixLength -= 1;
    rightSuffixLength -= 1;
  }

  const buildSegments = (source: string, suffixIndex: number): DiffSegment[] => {
    const segments: DiffSegment[] = [];
    const prefix = source.slice(0, prefixLength);
    const changed = source.slice(prefixLength, suffixIndex + 1);
    const suffix = source.slice(suffixIndex + 1);

    if (prefix) segments.push({ text: prefix, changed: false });
    if (changed) segments.push({ text: changed, changed: true });
    if (suffix) segments.push({ text: suffix, changed: false });
    if (!segments.length) segments.push({ text: '', changed: false });
    return segments;
  };

  return {
    left: buildSegments(leftText, leftSuffixLength),
    right: buildSegments(rightText, rightSuffixLength),
  };
};
