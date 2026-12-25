import type { ScreenWidgetChartType } from '@/app/ops-analysis/types/screen';

export interface ScreenWidgetDefinition {
  chartType: ScreenWidgetChartType;
  titleKey: string;
  descriptionKey: string;
  defaultWidth: number;
  defaultHeight: number;
}

const widget = (
  chartType: ScreenWidgetChartType,
  defaultWidth: number,
  defaultHeight: number,
  titleKey = `opsAnalysis.screen.widgets.${chartType}`,
): ScreenWidgetDefinition => ({
  chartType,
  titleKey,
  descriptionKey: `opsAnalysis.screen.widgetDescriptions.${chartType}`,
  defaultWidth,
  defaultHeight,
});

export const SCREEN_WIDGET_DEFINITIONS: ScreenWidgetDefinition[] = [
  widget('single', 300, 150),
  widget('multiValue', 360, 260),
  widget('gauge', 340, 240),
  widget('line', 520, 300),
  widget('bar', 520, 300),
  widget('pie', 360, 300),
  widget('table', 560, 360, 'dataSource.table'),
  widget('topN', 420, 320),
  widget('eventTable', 520, 360),
  widget('eventTimeline', 520, 360),
  widget('cardList', 520, 360),
  widget('radar', 360, 300),
  widget('nodeGraph', 620, 420),
  widget('topologyMap', 620, 420),
  widget('room3D', 640, 420, 'dataSource.room3D'),
  widget('networkStatusTopology', 620, 420),
  widget('application3D', 720, 460),
  widget('relatedTopology', 620, 420),
  widget('applicationTopology', 720, 480),
];

export const getScreenWidgetDefinition = (chartType: ScreenWidgetChartType) =>
  SCREEN_WIDGET_DEFINITIONS.find((item) => item.chartType === chartType);
