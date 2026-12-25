import { useRef, useState } from 'react';
import { isTransportCanceled } from '@/utils/requestCancellation';

export type AlertRefresh = 'refresh' | 'timer';

export interface AlertRefreshOptions {
  tab?: string;
  filtersConfig?: { level: string[]; state: string[] };
  myAlert?: boolean;
  text?: string;
}

function useAlertRequest<Result>(
  apply: (value: Result) => void,
  setLoadError?: (error: boolean) => void
) {
  const activeRequest = useRef<AbortController | null>(null);
  const [loading, setLoading] = useState(false);
  const cancel = () => activeRequest.current?.abort();

  async function run<Params, Response>(
    type: AlertRefresh,
    prepare: () => Params,
    request: (params: Params, signal: AbortSignal) => Promise<Response>,
    read: (response: Response) => Result
  ) {
    cancel();
    const controller = new AbortController();
    activeRequest.current = controller;
    const params = prepare();
    try {
      setLoading(type !== 'timer');
      if (type !== 'timer') setLoadError?.(false);
      const response = await request(params, controller.signal);
      if (controller.signal.aborted) return;
      apply(read(response));
      setLoadError?.(false);
    } catch (error) {
      if (controller.signal.aborted || isTransportCanceled(error)) return;
      if (!setLoadError) throw error;
      setLoadError(true);
    } finally {
      if (controller === activeRequest.current) setLoading(false);
    }
  }

  return { run, loading, cancel };
}

export function useAlertList<Row, ChartRow>() {
  const [listLoadError, setListLoadError] = useState(false);
  const [tableData, setTableData] = useState<Row[]>([]);
  const [chartData, setChartData] = useState<ChartRow[]>([]);
  const [pagination, setPagination] = useState({ current: 1, total: 0, pageSize: 20 });
  const table = useAlertRequest<{ rows: Row[]; total: number }>(({ rows, total }) => {
    setTableData(rows);
    setPagination((previous) => ({ ...previous, total }));
  }, setListLoadError);
  const chart = useAlertRequest<ChartRow[]>(setChartData);

  const cancelAllRequests = () => {
    table.cancel();
    chart.cancel();
  };

  return {
    tableData, setTableData, chartData, setChartData, pagination, setPagination,
    runTable: table.run,
    runChart: chart.run,
    tableLoading: table.loading,
    listLoadError,
    chartLoading: chart.loading,
    cancelAllRequests
  };
}
