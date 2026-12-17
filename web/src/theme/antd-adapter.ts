import { theme as antdTheme } from 'antd';
import type { ThemeConfig } from 'antd/es/config-provider/context';
import type { SemanticColorTokens, ThemeMode } from './contract';

export const createAntdTheme = (
  mode: ThemeMode,
  tokens: SemanticColorTokens
): ThemeConfig => ({
  cssVar: true,
  algorithm: mode === 'dark' ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
  token: {
    colorPrimary: tokens.interactionPrimary,
    colorBgLayout: tokens.surfacePage,
    colorBgContainer: tokens.surfaceContainer,
    colorText: tokens.textPrimary,
    colorTextSecondary: tokens.textSecondary,
    colorBorder: tokens.borderDefault,
    colorSuccess: tokens.statusSuccess,
    colorWarning: tokens.statusWarning,
    colorInfo: tokens.statusInfo,
    colorError: tokens.statusError,
  },
  components: {
    Menu: {
      itemBg: tokens.sideNavigationBackground,
      itemColor: tokens.sideNavigationText,
      itemHoverBg: tokens.sideNavigationHoverBackground,
      itemSelectedBg: tokens.sideNavigationActiveBackground,
      itemSelectedColor: tokens.sideNavigationActiveText,
    },
    Message: {
      contentPadding: '5px 12px',
    },
    Alert: {
      defaultPadding: '6px 12px',
      withDescriptionPadding: '8px 12px',
      withDescriptionIconSize: 16,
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
      headerBg: tokens.fillSubtle,
      headerColor: mode === 'dark' ? 'rgba(255,255,255, 0.5)' : '#667085',
      headerSortActiveBg: tokens.fillDefault,
      headerSortHoverBg: tokens.fillDefault,
      fixedHeaderSortActiveBg: tokens.fillDefault,
      bodySortBg: 'transparent',
      borderColor: tokens.borderSubtle,
      rowHoverBg: tokens.modalHeaderBackground,
      rowSelectedBg: tokens.interactionPrimarySoft,
      rowSelectedHoverBg: tokens.interactionPrimarySoft,
      rowExpandedBg: tokens.surfaceContainer,
      headerBorderRadius: 6,
    },
  },
});
