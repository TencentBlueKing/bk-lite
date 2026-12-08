/** Docker 资源趋势的本签会话。不写入存储，切签卸载后即丢。 */

export const DOCKER_TREND_TOP = 5;
export const DOCKER_TREND_CAP = 8;
export const DOCKER_TREND_CAP_TOAST = '最多同时对比 8 个容器';

/** 单击聚焦后的系列指示。不再写「N 个容器」，避免看起来仍是多线等权。 */
export const trendFocusCaption = (name: string): string => `聚焦：${name}`;

export interface ContainerTrendSession {
  pinned: ReadonlySet<string>;
  highlight: string | null;
  hidden: ReadonlySet<string>;
}

export const emptyContainerTrendSession = (): ContainerTrendSession => ({
  pinned: new Set<string>(),
  highlight: null,
  hidden: new Set<string>()
});

/**
 * `ranked` 已按该卡峰值从高到低排好。
 * 先取自动 Top，再并入钉选；超过上限时从末尾丢掉未钉选的自动 Top。
 */
export const plottedWithPins = (
  ranked: readonly string[],
  pinned: ReadonlySet<string>,
  top = DOCKER_TREND_TOP,
  cap = DOCKER_TREND_CAP
): string[] => {
  const chosen = ranked.slice(0, Math.max(0, top));
  ranked.forEach((name) => {
    if (pinned.has(name) && !chosen.includes(name)) chosen.push(name);
  });
  while (chosen.length > cap) {
    let removeAt = -1;
    for (let index = chosen.length - 1; index >= 0; index -= 1) {
      const name = chosen[index];
      if (name && !pinned.has(name)) {
        removeAt = index;
        break;
      }
    }
    if (removeAt < 0) break;
    chosen.splice(removeAt, 1);
  }
  const keep = new Set(chosen);
  return ranked.filter((name) => keep.has(name));
};

/**
 * 单击聚焦时趋势只留该容器。高亮不在当前已选集合里时，仍画钉选或默认 Top。
 */
export const visibleTrendNames = (
  plotted: readonly string[],
  highlight: string | null
): string[] => (
  highlight && plotted.includes(highlight) ? [highlight] : [...plotted]
);

export const applyContainerTrendClick = (
  session: ContainerTrendSession,
  name: string,
  ranked: readonly string[]
): { session: ContainerTrendSession; toast: string | null } => {
  if (session.pinned.has(name)) {
    const pinned = new Set(session.pinned);
    pinned.delete(name);
    const plotted = plottedWithPins(ranked, pinned);
    return {
      session: {
        ...session,
        pinned,
        highlight: session.highlight && plotted.includes(session.highlight) && session.highlight !== name
          ? session.highlight
          : null
      },
      toast: null
    };
  }
  const plotted = plottedWithPins(ranked, session.pinned);
  if (plotted.includes(name)) {
    const hidden = new Set(session.hidden);
    const highlight = session.highlight === name ? null : name;
    if (highlight === name) hidden.delete(name);
    return {
      session: { ...session, highlight, hidden },
      toast: null
    };
  }
  const livePins = ranked.filter((item) => session.pinned.has(item)).length;
  if (livePins >= DOCKER_TREND_CAP) {
    return { session, toast: DOCKER_TREND_CAP_TOAST };
  }
  const pinned = new Set(session.pinned);
  pinned.add(name);
  const hidden = new Set(session.hidden);
  hidden.delete(name);
  const nextPlotted = plottedWithPins(ranked, pinned);
  return {
    session: {
      pinned,
      hidden,
      highlight: session.highlight && nextPlotted.includes(session.highlight) ? session.highlight : null
    },
    toast: null
  };
};

export const toggleTrendVisibility = (
  session: ContainerTrendSession,
  name: string
): ContainerTrendSession => {
  const hidden = new Set(session.hidden);
  if (hidden.has(name)) hidden.delete(name);
  else hidden.add(name);
  return {
    ...session,
    hidden,
    highlight: hidden.has(name) && session.highlight === name ? null : session.highlight
  };
};
