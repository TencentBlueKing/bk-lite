/** 按节点趋势的本签会话。不写入存储，切签卸载后即丢。 */

export const ES_TREND_TOP = 5;
export const ES_TREND_CAP = 8;
export const ES_TREND_CAP_TOAST = '最多同时对比 8 个节点';

export const trendFocusCaption = (name: string): string => `聚焦：${name}`;

export interface NodeTrendSession {
  pinned: ReadonlySet<string>;
  highlight: string | null;
}

export const emptyNodeTrendSession = (): NodeTrendSession => ({
  pinned: new Set<string>(),
  highlight: null
});

/**
 * `ranked` 已按窗口峰值从高到低排好。
 * 没有钉选时画自动 Top。有钉选时把钉选叠在自动 Top 上，合计硬顶 8，多出来的从自动 Top 末尾丢掉，不挤掉钉选。
 */
export const plottedNodeIds = (
  ranked: readonly string[],
  pinned: ReadonlySet<string>,
  top = ES_TREND_TOP,
  cap = ES_TREND_CAP
): string[] => {
  const limit = Math.max(0, cap);
  const pins = ranked.filter((id) => pinned.has(id)).slice(0, limit);
  const pinnedIds = new Set(pins);
  const auto = ranked.slice(0, Math.max(0, top)).filter((id) => !pinnedIds.has(id));
  const drawn = [...pins];
  auto.forEach((id) => {
    if (drawn.length < limit) drawn.push(id);
  });
  return drawn;
};

/** 单击聚焦时只留这一条，即使它不在 Top5 里。禁止 Top5 ∪ 选中。 */
export const visibleNodeIds = (
  plotted: readonly string[],
  highlight: string | null
): string[] => (highlight ? [highlight] : [...plotted]);

/** 单击排行只切换聚焦，不改钉选。再点同一行退出聚焦。 */
export const applyNodeTrendClick = (
  session: NodeTrendSession,
  id: string
): { session: NodeTrendSession; toast: string | null } => ({
  session: {
    ...session,
    highlight: session.highlight === id ? null : id
  },
  toast: null
});

/** 行内图钉加入或取消对比。硬顶 8，超额只提示，不改当前聚焦，也不丢掉已钉的节点。 */
export const pinNodeTrend = (
  session: NodeTrendSession,
  id: string,
  ranked: readonly string[]
): { session: NodeTrendSession; toast: string | null } => {
  if (session.pinned.has(id)) {
    const pinned = new Set(session.pinned);
    pinned.delete(id);
    return { session: { ...session, pinned }, toast: null };
  }
  const livePins = ranked.filter((item) => session.pinned.has(item)).length;
  if (livePins >= ES_TREND_CAP) {
    return { session, toast: ES_TREND_CAP_TOAST };
  }
  const pinned = new Set(session.pinned);
  pinned.add(id);
  return { session: { ...session, pinned }, toast: null };
};
