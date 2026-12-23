import { vi } from 'vitest';
import type { useTableConfig as useTableConfigHook } from '../widgetConfig/hooks/useTableConfig';

export const useTableConfig = (): ReturnType<typeof useTableConfigHook> => ({
  displayColumns: [],
  filterFields: [],
  detectedDisplayColumns: [],
  displayColumnsError: '',
  paramsChangedAfterProbe: false,
  isProbingColumns: false,
  setDisplayColumns: vi.fn(),
  setFilterFields: vi.fn(),
  setDetectedDisplayColumns: vi.fn(),
  setDisplayColumnsError: vi.fn(),
  setParamsChangedAfterProbe: vi.fn(),
  resetTableConfig: vi.fn(),
  handleChartTypeChange: vi.fn(),
  probeDefaultDisplayColumns: vi.fn(async () => []),
  sectionActions: {
    onAddFilterField: vi.fn(),
    onDeleteFilterField: vi.fn(),
    onFilterFieldChange: vi.fn(),
    onAddDisplayColumn: vi.fn(),
    onDeleteDisplayColumn: vi.fn(),
    onDisplayColumnChange: vi.fn(),
    onDisplayColumnStyleChange: vi.fn(),
    onDisplayColumnKeyBlur: vi.fn(),
    onDisplayColumnDragEnd: vi.fn(),
    onReProbeColumns: vi.fn(),
    onAddNewFilterField: vi.fn(),
    onAddNewDisplayColumn: vi.fn(),
  },
});
