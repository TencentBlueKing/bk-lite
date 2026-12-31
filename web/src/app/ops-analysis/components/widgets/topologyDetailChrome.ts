import type { CSSProperties } from 'react';
import type { ThemeConfig } from 'antd/es/config-provider/context';

import {
  APP_VIEW_FULLSCREEN_EVENT,
  isAppViewFullscreenActive,
} from '@/components/app-view-fullscreen';
import {
  buildScreenContentTokenStyle,
  createScreenAntdTheme,
} from '@/app/ops-analysis/utils/screenWidgetTokens';
import {
  isScreenChartThemeMode,
  type OpsChartThemeMode,
} from '@/app/ops-analysis/utils/chartTheme';
import { createAntdTheme } from '@/theme/antd-adapter';
import type { SemanticColorTokens, ThemeMode } from '@/theme';

export { APP_VIEW_FULLSCREEN_EVENT };

/** 大屏单独呈现时抽屉会离开画布，用实色，避免半透明表面透出底下的画面。 */
const SCREEN_DRAWER_SURFACE = {
  'screen-dark': '#14243a',
  'screen-light': '#ffffff',
} as const;

const SYSTEM_DRAWER_SURFACE = 'var(--color-modal-header-color)';

const topologyDrawerSurface = (mode?: OpsChartThemeMode) => (
  mode === 'screen-dark' || mode === 'screen-light'
    ? SCREEN_DRAWER_SURFACE[mode]
    : SYSTEM_DRAWER_SURFACE
);

/**
 * 页面上只剩大屏、没有系统外壳时，详情才跟随大屏主题。
 * 分享页用已有 shareMode；全屏预览用 data-app-view-fullscreen；
 * 浏览器全屏（轮播播放）与 fullscreenPopupContainer 同一条件。
 */
export function screenDetailFollowsScreenTheme(input: {
  shareMode: boolean;
  appViewFullscreen: boolean;
  browserFullscreen: boolean;
}): boolean {
  return input.shareMode || input.appViewFullscreen || input.browserFullscreen;
}

export function readScreenDetailPresentation(shareMode: boolean): boolean {
  if (shareMode) return true;
  if (typeof document === 'undefined') return false;
  return screenDetailFollowsScreenTheme({
    shareMode: false,
    appViewFullscreen: isAppViewFullscreenActive(),
    browserFullscreen: document.fullscreenElement instanceof HTMLElement,
  });
}

export function resolveTopologyDetailChrome(input: {
  chartThemeMode?: OpsChartThemeMode;
  presentedAlone: boolean;
  systemMode: ThemeMode;
  systemTokens: SemanticColorTokens;
}): {
  theme?: ThemeConfig;
  /** 只有大屏单独呈现时才铺实色。内嵌预览留空，交给 OperateDrawer 默认表面。 */
  surface?: string;
  contentStyle?: CSSProperties;
} {
  const followScreen = isScreenChartThemeMode(input.chartThemeMode) && input.presentedAlone;
  if (followScreen) {
    const theme = createScreenAntdTheme(input.chartThemeMode, input.systemTokens);
    return {
      theme: theme ? { ...theme, inherit: false } : undefined,
      surface: topologyDrawerSurface(input.chartThemeMode),
      contentStyle: buildScreenContentTokenStyle(input.chartThemeMode),
    };
  }
  // 大屏组件外层 ConfigProvider 会穿过门户。内嵌预览用系统主题盖住它，
  // 表面色不再改写，标题/正文/底栏走 OperateDrawer 默认样式。
  if (isScreenChartThemeMode(input.chartThemeMode)) {
    return {
      theme: {
        ...createAntdTheme(input.systemMode, input.systemTokens),
        inherit: false,
      },
      surface: undefined,
      contentStyle: undefined,
    };
  }
  return {
    theme: undefined,
    surface: undefined,
    contentStyle: undefined,
  };
}
