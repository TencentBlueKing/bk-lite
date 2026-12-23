import { useRef, useState } from 'react';

export type AlertRefresh = 'refresh' | 'timer';

export interface AlertRefreshOptions {
  tab?: string;
  filtersConfig?: { level: string[]; state: string[] };
  myAlert?: boolean;
  text?: string;
}

function useAlertRequest<Result>(apply: (value: Result) => void) {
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
      const response = await request(params, controller.signal);
      if (controller === activeRequest.current) apply(read(response));
    } finally {
      if (controller === activeRequest.current) setLoading(false);
    }
  }

  return { run, loading, cancel };
}

export function useAlertList<Row, ChartRow>() {
  const [tableData, setTableData] = useState<Row[]>([]);
  const [chartData, setChartData] = useState<ChartRow[]>([]);
  const [pagination, setPagination] = useState({ current: 1, total: 0, pageSize: 20 });
  const table = useAlertRequest<{ rows: Row[]; total: number }>(({ rows, total }) => {
    setTableData(rows);
    setPagination((previous) => ({ ...previous, total }));
  });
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
    chartLoading: chart.loading,
    cancelAllRequests
  };
}
