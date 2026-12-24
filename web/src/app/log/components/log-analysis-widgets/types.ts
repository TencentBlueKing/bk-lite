export interface TableDataItem {
  id?: number | string;
  [key: string]: any;
}

export interface DashboardBarChartProps {
  rawData: any;
  loading?: boolean;
  config?: any;
  onReady?: (ready: boolean) => void;
}
