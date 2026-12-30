import {
  CARD_GAP,
  CARD_WORLD_HEIGHT,
  CARD_WORLD_WIDTH,
  resolveNeonLevel,
  type Application3DNeonLevel,
} from './application3DVisual';

export interface Application3DLayout {
  columns: number;
  rows: number;
  rowCardCounts: number[];
  cardWidth: number;
  cardHeight: number;
  gapX: number;
  gapY: number;
  wallWidth: number;
  wallHeight: number;
  cameraPosition: { x: number; y: number; z: number };
}

export type Application3DCardTone = 'normal' | 'critical' | 'error' | 'warning' | 'info' | 'unknown';

/** Locale lookup used by Wall canvas chrome (outside React). */
export type Application3DTranslate = (
  id: string,
  defaultMessage?: string,
  values?: Record<string, string | number>,
) => string;

export interface Application3DCardVisual {
  /** Wall card title; demo data may keep a 本地演示- prefix. */
  title: string;
  /** Human-readable status line; not color-only. */
  statusLabel: string;
  /** Coverage gap on the status row; empty when complete or missing a denominator. */
  coverageLabel: string;
  /** Legacy neon level for canvas fill / border / badge. */
  neonLevel: Application3DNeonLevel;
  /** Wall-card visual bucket. Mapping stays on resolveNeonLevel. */
  cardTone: Application3DCardTone;
  showBadge: boolean;
  badgeText: string;
}

/** Fallback translator keeps Chinese defaults when callers omit locale. */
export const defaultApplication3DTranslate: Application3DTranslate = (
  _id,
  defaultMessage = '',
  values,
) => {
  if (!values) return defaultMessage;
  return defaultMessage.replace(/\{(\w+)\}/g, (_, key) => (
    values[key] == null ? `{${key}}` : String(values[key])
  ));
};

/** Canvas scene lives outside React; keep the live `t` without dropping interpolation values. */
export const bindApplication3DTranslate = (
  current: { current: Application3DTranslate },
): Application3DTranslate => (id, defaultMessage, values) => current.current(id, defaultMessage, values);

export const APPLICATION3D_CAMERA_FOV = 34;
const WALL_CAMERA_HEIGHT_FACTOR = 0.04;
const WALL_FRAME_FILL = 0.94;
const WALL_MAX_CARD_WIDTH_FRACTION = 0.41;
const WALL_MAX_CARD_HEIGHT_FRACTION = 0.34;
const WALL_CARD_WIDTH_ALLOWANCE_FROM_HEIGHT = 0.60;
// Clear the toolbar, the page label, and the wings in application3DChrome.css.
const WALL_VERTICAL_GUTTER = 64;
const WALL_PAGE_WING_GUTTER = 84;

export const buildApplication3DLayout = (
  count: number,
  viewport: { width: number; height: number; hasPageWings?: boolean },
  fovDeg = APPLICATION3D_CAMERA_FOV,
): Application3DLayout => {
  const width = Math.max(viewport.width, 1);
  const height = Math.max(viewport.height, 1);
  const wingGutter = viewport.hasPageWings ? Math.min(WALL_PAGE_WING_GUTTER, width * 0.3) : 0;
  const availableWidth = width - 2 * Math.max(width * 0.06, wingGutter);
  const availableHeight = height - 2 * Math.max(height * 0.06, Math.min(WALL_VERTICAL_GUTTER, height / 3));
  const safeCount = Math.max(0, Math.floor(count));

  let columns = 1;
  let rows = 1;
  let wallWidth = CARD_WORLD_WIDTH;
  let wallHeight = CARD_WORLD_HEIGHT;
  let fittedScale = Math.min(availableWidth / wallWidth, availableHeight / wallHeight);
  let bestScore = 0;

  const firstColumnCount = safeCount === 2 && availableWidth >= availableHeight ? 2 : 1;
  for (let candidate = firstColumnCount; candidate <= safeCount; candidate += 1) {
    const candidateRows = Math.ceil(safeCount / candidate);
    const candidateWidth = candidate * (CARD_WORLD_WIDTH + CARD_GAP) - CARD_GAP;
    const candidateHeight = candidateRows * (CARD_WORLD_HEIGHT + CARD_GAP) - CARD_GAP;
    const scale = Math.min(availableWidth / candidateWidth, availableHeight / candidateHeight);
    const slots = candidate * candidateRows;
    const emptyFraction = (slots - safeCount) / slots;
    const tallGrid = availableWidth > availableHeight ? Math.max(0, 1 - candidate / candidateRows) : 0;
    const score = scale * (1 - 0.4 * emptyFraction - 0.35 * tallGrid);
    if (score > bestScore) {
      bestScore = score;
      columns = candidate;
      rows = candidateRows;
      wallWidth = candidateWidth;
      wallHeight = candidateHeight;
      fittedScale = scale;
    }
  }

  // Keep some width allowance in tall panels so sparse pages still display larger cards.
  const preferredCardWidth = Math.max(
    availableWidth * WALL_MAX_CARD_WIDTH_FRACTION,
    availableHeight * WALL_CARD_WIDTH_ALLOWANCE_FROM_HEIGHT,
  );
  const maxScale = Math.min(
    Math.min(availableWidth / 2, preferredCardWidth) / CARD_WORLD_WIDTH,
    (availableHeight * WALL_MAX_CARD_HEIGHT_FRACTION) / CARD_WORLD_HEIGHT,
  );
  const pixelsPerWorldUnit = Math.min(fittedScale, maxScale) * WALL_FRAME_FILL;
  const focalLength = height / (2 * Math.tan((fovDeg * Math.PI) / 360));

  return {
    columns,
    rows,
    rowCardCounts: Array.from({ length: rows }, (_, row) => Math.min(columns, safeCount - row * columns)),
    cardWidth: CARD_WORLD_WIDTH,
    cardHeight: CARD_WORLD_HEIGHT,
    gapX: CARD_GAP,
    gapY: CARD_GAP,
    wallWidth,
    wallHeight,
    cameraPosition: {
      x: 0,
      y: wallHeight * WALL_CAMERA_HEIGHT_FACTOR,
      z: focalLength / pixelsPerWorldUnit,
    },
  };
};

export const UNKNOWN_STATUS_BADGE = '--';

export const formatDegradedText = (value: string | null | undefined) =>
  (value ?? '').trim() || UNKNOWN_STATUS_BADGE;

export const formatApplication3DHostCoverage = (
  coverage: { monitored: number; total: number } | undefined,
  t: Application3DTranslate,
): string => {
  if (!coverage || coverage.total <= 0 || coverage.monitored >= coverage.total) {
    return '';
  }
  return t('dashboard.application3DHostCoverage', '监控覆盖 {monitored}/{total}', {
    monitored: coverage.monitored,
    total: coverage.total,
  });
};

export const formatApplicationAlarmBadge = (count: number | null): string => {
  if (count === null) return '?';
  if (count >= 100) return '99+';
  return String(Math.max(0, Math.floor(count)));
};

export const formatApplication3DCardTitle = (name: string): string => name.trim();

export const neonLevelToCardTone = (level: Application3DNeonLevel): Application3DCardTone => {
  if (level === 'fatal') return 'critical';
  if (level === 'remain') return 'unknown';
  return level;
};

/** Corner count chips are unused; status lives in the tag. */
export const shouldShowApplication3DAlertBadge = (_health: {
  state: string;
  activeAlarmCount: number | null;
}): boolean => false;

export const resolveApplication3DBadge = (
  health: {
    state: string;
    activeAlarmCount: number | null;
  },
  tone: Application3DCardTone,
): { showBadge: boolean; badgeText: string } => {
  if (tone === 'unknown') {
    return { showBadge: false, badgeText: UNKNOWN_STATUS_BADGE };
  }
  return {
    showBadge: false,
    badgeText: formatApplicationAlarmBadge(health.activeAlarmCount ?? 0),
  };
};

const cardStatusLabel = (
  item: {
    health: {
      state: string;
      highestSeverity: { id: string } | null;
    };
  },
  tone: Application3DCardTone,
  t: Application3DTranslate,
): string => {
  if (item.health.state === 'normal') {
    return t('dashboard.application3DStatus_normal', '运行正常');
  }
  // Active alerts with empty/unmapped level: treat as warning (not critical/unknown).
  if (item.health.state === 'alarming' && !item.health.highestSeverity) {
    return t('dashboard.application3DStatus_warning', '警告');
  }
  if (tone === 'critical') return t('dashboard.application3DStatus_critical', '严重告警');
  if (tone === 'error') return t('dashboard.application3DStatus_error', '错误');
  if (tone === 'warning') return t('dashboard.application3DStatus_warning', '警告');
  if (tone === 'info') return t('dashboard.application3DStatus_info', '提示');
  return t('dashboard.application3DStatus_unknown', '状态未知');
};

/**
 * Resolve Wall card chrome from health DTO.
 * Unknown reasons (unavailable / no_application / no_host) share state=unknown.
 * Alarming cards use highestSeverity so they are not collapsed into one look.
 * Coverage is a separate muted label on the status row; it never rewrites status.
 */
export const resolveApplication3DCardVisual = (
  item: {
    name: string;
    health: {
      state: string;
      reason: string;
      activeAlarmCount: number | null;
      highestSeverity: { id: string; label: string; color: string } | null;
    };
    hostCoverage?: { monitored: number; total: number };
  },
  t: Application3DTranslate = defaultApplication3DTranslate,
): Application3DCardVisual => {
  const { health } = item;
  const neonLevel = resolveNeonLevel(item);
  const cardTone = neonLevelToCardTone(neonLevel);
  const { badgeText } = resolveApplication3DBadge(health, cardTone);
  const baseLabel = cardStatusLabel(item, cardTone, t);
  const counted =
    cardTone !== 'normal' &&
    cardTone !== 'unknown' &&
    /^\d+$/.test(badgeText) &&
    badgeText !== '0';

  return {
    title: formatApplication3DCardTitle(item.name),
    statusLabel: counted ? `${baseLabel} ${badgeText}` : baseLabel,
    coverageLabel: formatApplication3DHostCoverage(item.hostCoverage, t),
    neonLevel,
    cardTone,
    showBadge: false,
    badgeText,
  };
};
