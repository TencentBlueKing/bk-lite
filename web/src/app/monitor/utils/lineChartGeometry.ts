const getNiceStep = (rawStep: number) => {
  if (!Number.isFinite(rawStep) || rawStep <= 0) {
    return 1;
  }

  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const normalized = rawStep / magnitude;

  if (normalized <= 1) return magnitude;
  if (normalized <= 2) return 2 * magnitude;
  if (normalized <= 5) return 5 * magnitude;
  return 10 * magnitude;
};

export const formatAxisNumber = (value: number) => {
  if (!Number.isFinite(value)) {
    return '';
  }

  if (Math.abs(value) >= 1000) {
    return value.toLocaleString(undefined, { maximumFractionDigits: 0 });
  }

  if (Number.isInteger(value)) {
    return `${value}`;
  }

  return value.toFixed(2).replace(/\.0+$/, '').replace(/(\.\d*[1-9])0+$/, '$1');
};

export const buildNiceAxis = (
  rawDomain: [number | 'auto', number | 'auto'],
  tickCount: number
) => {
  const [rawMin, rawMax] = rawDomain;
  const minValue = typeof rawMin === 'number' ? rawMin : 0;
  const maxValue = typeof rawMax === 'number' ? rawMax : minValue + 1;
  const span = Math.max(maxValue - minValue, 1e-6);
  const step = getNiceStep(span / Math.max(tickCount - 1, 1));

  let niceMin = Math.floor(minValue / step) * step;
  let niceMax = Math.ceil(maxValue / step) * step;

  if (minValue >= 0) {
    niceMin = Math.max(0, niceMin);
  }

  if (niceMax <= niceMin) {
    niceMax = niceMin + step;
  }

  const ticks: number[] = [];
  for (let current = niceMin; current <= niceMax + step / 2; current += step) {
    ticks.push(Number(current.toFixed(10)));
  }

  return {
    domain: [niceMin, niceMax] as [number, number],
    ticks
  };
};

export const getYAxisDomain = (
  data: Array<Record<string, unknown>>,
  chartAreaKeys: string[],
  threshold: Array<{ value: number | null; method: string }>
): [number | 'auto', number | 'auto'] => {
  // 获取数据中的所有值
  const dataValues: number[] = [];
  data.forEach((item) => {
    chartAreaKeys.forEach((key) => {
      const val = item[key];
      if (typeof val === 'number' && !isNaN(val)) {
        dataValues.push(val);
      }
    });
  });

  if (!dataValues.length && !threshold.length) {
    return [0, 'auto'];
  }

  const dataMin = dataValues.length ? Math.min(...dataValues) : 0;
  const dataMax = dataValues.length ? Math.max(...dataValues) : 0;
  const dataSpan = dataMax - dataMin;
  const basePadding = dataSpan > 0
    ? dataSpan * 0.12
    : Math.max(Math.abs(dataMax || dataMin) * 0.18, 0.6);
  let yMin = dataMin - basePadding;
  let yMax = dataMax + basePadding;

  if (dataValues.length && dataMin >= 0) {
    yMin = Math.max(0, yMin);
  }

  if (dataValues.length && dataSpan === 0) {
    if (dataMax === 0) {
      yMax = 1;
    } else {
      yMin = Math.max(dataMin >= 0 ? 0 : dataMin - basePadding, dataMin - basePadding);
      yMax = dataMax + basePadding;
    }
  }

  if (!threshold.length) {
    return [yMin, yMax];
  }

  // 获取所有有效阈值
  const validThresholdItems = threshold.filter(
    (item) => item.value !== null && item.value !== undefined
  );
  const thresholdValues = validThresholdItems.map(
    (item) => item.value as number
  );
  // 如果没有数据或阈值，返回自动计算
  if (!thresholdValues.length) {
    return [yMin, yMax];
  }
  const thresholdMax = Math.max(...thresholdValues);
  const thresholdMin = Math.min(...thresholdValues);

  // 检查是否有"大于"类型的阈值（需要向上显示阴影区域）
  const hasGreaterThan = validThresholdItems.some(
    (item) => item.method === '>' || item.method === '>=' || !item.method
  );

  if (thresholdMin < yMin) {
    yMin = thresholdMin;
  }

  if (thresholdMax > yMax) {
    yMax = hasGreaterThan ? Math.ceil(thresholdMax * 1.1) : thresholdMax;
  }

  if (yMin >= 0) {
    yMin = Math.max(0, yMin);
  }

  return [yMin, yMax];
};

export const getThresholdLabelOffsets = (
  validItems: Array<{ numValue: number; uniqueKey: string }>,
  containerHeight: number,
  axisDomain: [number, number]
): Record<string, number> => {
  // 计算 Y 轴像素高度（估算，减去上下边距）
  const chartHeight = (containerHeight || 300) - 40;
  const yMin = axisDomain[0];
  const yMax =
    axisDomain[1] || Math.max(...validItems.map((i) => i.numValue), 1);
  const yRange = yMax - yMin || 1;

  // 为每个标签计算 dy 偏移量，避免重叠
  const LABEL_HEIGHT = 16; // 标签高度
  const MIN_LABEL_DISTANCE = LABEL_HEIGHT + 4; // 最小标签间距（像素）
  const BOTTOM_LIMIT = chartHeight - 10; // 底部限制，避免与X轴重叠
  const TOP_LIMIT = 5; // 顶部限制，避免被裁剪

  // 使用 uniqueKey 作为键存储偏移量
  const labelOffsets: Record<string, number> = {};
  // 记录每个标签的最终渲染 Y 位置（从顶部算起的像素）
  const finalPositions: number[] = [];
  // 记录每个标签的原始 Y 位置
  const originalPositions: number[] = [];

  // 第一步：计算每个标签的原始位置
  for (let i = 0; i < validItems.length; i++) {
    const current = validItems[i];
    const currentYPixel =
      ((yMax - current.numValue) / yRange) * chartHeight;
    originalPositions.push(currentYPixel);
    finalPositions.push(currentYPixel); // 初始化为原始位置
  }

  // 第二步：从下往上处理，检查是否压着X轴或重叠
  for (let i = validItems.length - 1; i >= 0; i--) {
    let currentY = finalPositions[i];

    // 检查是否超出底部限制（压着X轴）
    if (currentY > BOTTOM_LIMIT) {
      currentY = BOTTOM_LIMIT;
      finalPositions[i] = currentY;
    }

    // 检查是否与下一个标签重叠（下一个标签在下方，索引更大）
    if (i < validItems.length - 1) {
      const nextY = finalPositions[i + 1];
      const distance = nextY - currentY;

      if (distance < MIN_LABEL_DISTANCE) {
        // 重叠了，当前标签需要往上移
        currentY = nextY - MIN_LABEL_DISTANCE;
        finalPositions[i] = currentY;
      }
    }

    // 检查是否超出顶部限制
    if (currentY < TOP_LIMIT) {
      currentY = TOP_LIMIT;
      finalPositions[i] = currentY;
    }
  }

  // 第三步：从上往下再检查一次，确保顶部标签被限制后，下面的标签也正确排列
  for (let i = 1; i < validItems.length; i++) {
    const prevY = finalPositions[i - 1];
    let currentY = finalPositions[i];

    // 检查是否与上一个标签重叠
    const distance = currentY - prevY;
    if (distance < MIN_LABEL_DISTANCE) {
      currentY = prevY + MIN_LABEL_DISTANCE;
      finalPositions[i] = currentY;
    }
  }

  // 第四步：计算偏移量
  for (let i = 0; i < validItems.length; i++) {
    const current = validItems[i];
    labelOffsets[current.uniqueKey] =
      finalPositions[i] - originalPositions[i];
  }

  return labelOffsets;
};
