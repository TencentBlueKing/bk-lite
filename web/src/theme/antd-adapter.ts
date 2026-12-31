import { theme as antdTheme } from 'antd';
import type { ThemeConfig } from 'antd/es/config-provider/context';
import type { SemanticColorTokens, ThemeMode } from './contract';
import { FONT_MONO, FONT_SANS } from './fonts';

export const createAntdTheme = (
  mode: ThemeMode,
  tokens: SemanticColorTokens
): ThemeConfig => ({
  cssVar: true,
  algorithm: mode === 'dark' ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
  token: {
    colorPrimary: tokens.interactionPrimary,
    colorLink: tokens.textLink,
    colorLinkHover: tokens.textLink,
    colorBgLayout: tokens.surfacePage,
    colorBgContainer: tokens.surfaceContainer,
    colorText: tokens.textPrimary,
    colorTextSecondary: tokens.textSecondary,
    colorTextTertiary: tokens.textTertiary,
    colorTextQuaternary: tokens.textDisabled,
    colorTextPlaceholder: 'var(--color-text-placeholder)',
    colorBorder: tokens.borderDefault,
    colorBorderSecondary: tokens.borderSubtle,
    colorFillAlter: tokens.fillSubtle,
    colorSuccess: tokens.statusSuccess,
    colorWarning: tokens.statusWarning,
    colorInfo: tokens.statusInfo,
    colorError: tokens.statusError,
    fontFamily: FONT_SANS,
    fontFamilyCode: FONT_MONO,
  },
  components: {
    Input: {
      controlHeightSM: 26,
      colorBorder: tokens.borderStrong,
      hoverBorderColor: tokens.interactionPrimary,
      activeBorderColor: tokens.interactionPrimary,
    },
    Select: {
      colorBorder: tokens.borderStrong,
    },
    DatePicker: {
      colorBorder: tokens.borderStrong,
    },
    Menu: {
      itemBg: tokens.sideNavigationBackground,
      itemColor: tokens.sideNavigationText,
      itemHoverBg: tokens.sideNavigationHoverBackground,
      itemSelectedBg: tokens.sideNavigationActiveBackground,
      itemSelectedColor: tokens.sideNavigationActiveText,
    },
    Modal: {
      titleFontSize: 15,
    },
    Table: {
      cellFontSize: 14,
      cellFontSizeMD: 14,
      cellFontSizeSM: 13,
      // 行框 20px，行内控件 24px。small 上下 3，行 31；middle 上下 5，行 35；large 上下 9，行 43。
      cellPaddingBlockSM: 3,
      cellPaddingInlineSM: 8,
      cellPaddingBlockMD: 5,
      cellPaddingInlineMD: 8,
      cellPaddingBlock: 9,
      cellPaddingInline: 12,
      headerBg: 'var(--table-header-bg)',
      headerColor: 'var(--table-header-text)',
      headerSplitColor: 'var(--table-header-split)',
      headerSortActiveBg: tokens.fillDefault,
      headerSortHoverBg: tokens.fillDefault,
      fixedHeaderSortActiveBg: tokens.fillDefault,
      bodySortBg: 'transparent',
      borderColor: 'var(--table-row-border)',
      rowHoverBg: 'var(--table-row-hover)',
      rowSelectedBg: 'var(--table-row-selected)',
      rowSelectedHoverBg: 'var(--table-row-selected-hover)',
      rowExpandedBg: tokens.surfaceContainer,
      headerBorderRadius: 6,
    },
  },
});
