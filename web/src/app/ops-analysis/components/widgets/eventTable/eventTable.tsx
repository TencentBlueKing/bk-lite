import React, {
  useEffect,
  useMemo,
  useState,
} from 'react';
import { Tooltip } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type {
  TableColumnConfigItem,
} from '@/app/ops-analysis/types/dashBoard';
import { useTranslation } from '@/utils/i18n';
import {
  WidgetTableFrame,
  type WidgetTableProps,
  type WidgetTableRow,
} from '../shared/tableFrame';
import { EventTableDetail } from './eventTableDetail';
import { useTableServerQuery } from '@/app/ops-analysis/utils/useTableServerQuery';
import WidgetState from '@/app/ops-analysis/components/widget-state';
import { useInteractionSurface } from '@/app/ops-analysis/context/interactionSurface';
import { InteractionActionCell, useWidgetDataLink } from '@/app/ops-analysis/components/interactionTitleIcon';
import {
  interactionActionColumnTitle,
  interactionActionLinkText,
  isFirstActionColumn,
  readWidgetInteraction,
  tableRowLinkPoint,
  withInteractionActionColumn,
} from '@/app/ops-analysis/utils/interactionLink';
const DEFAULT_CELL_MAX_WIDTH = 260;

const EventTable: React.FC<WidgetTableProps> = ({
  rawData,
  loading = false,
  onReady,
  config,
  dataSource,
  screenRenderContext,
  onQueryChange,
}) => {
  const { t } = useTranslation();
  const surface = useInteractionSurface();
  const { openPoint } = useWidgetDataLink(config);
  const dataLink = readWidgetInteraction(config);
  const dataLinkName = dataLink?.kind === 'data' ? dataLink.name : '';
  const [expandedRowKeys, setExpandedRowKeys] = useState<React.Key[]>([]);
  const query = useTableServerQuery<WidgetTableRow>({
    rawData,
    sourceParams: dataSource?.params,
    savedParams: config?.dataSourceParams,
    onQueryChange,
  });
  const { rows } = query;
  const configuredColumns = useMemo<TableColumnConfigItem[]>(() => {
    return (config?.tableConfig?.columns || [])
      .filter((col) => col.visible)
      .sort((a, b) => a.order - b.order);
  }, [config?.tableConfig?.columns]);

  useEffect(() => {
    setExpandedRowKeys([]);
  }, [rawData]);

  useEffect(() => {
    if (!loading) {
      onReady?.(rows.length > 0);
    }
  }, [loading, onReady, rows.length]);

  const columnConfigs = useMemo(() => {
    return withInteractionActionColumn(configuredColumns, dataLink, surface, {
      key: '__interaction',
      title: interactionActionColumnTitle(t),
      columnType: 'actions',
      visible: true,
      order: configuredColumns.length,
    });
  }, [configuredColumns, dataLink, surface, t]);

  const columns = useMemo((): ColumnsType<WidgetTableRow> => {
    return columnConfigs.map((col, columnIndex) => {
      const column: any = {
        title: col.title,
        dataIndex: col.key,
        key: col.key,
        ellipsis: { showTitle: false },
        render: (text: any, record: WidgetTableRow) => {
          if (col.columnType === 'actions') {
            return (
              <InteractionActionCell
                link={dataLink}
                surface={surface}
                isFirst={isFirstActionColumn(columnConfigs, columnIndex)}
                label={interactionActionLinkText(dataLinkName, t)}
                onOpen={() => openPoint(tableRowLinkPoint(record))}
              />
            );
          }
          return (
            <Tooltip placement="topLeft" title={text?.toString()}>
              <div
                style={{
                  maxWidth: col.width || DEFAULT_CELL_MAX_WIDTH,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {text?.toString() ?? '-'}
              </div>
            </Tooltip>
          );
        },
      };

      if (col.width) {
        column.width = col.width;
      }

      return column;
    });
  }, [columnConfigs, dataLink, dataLinkName, openPoint, surface, t]);

  return (
    <WidgetTableFrame
      className="ops-analysis-event-table"
      config={config}
      screenRenderContext={screenRenderContext}
      query={query}
      rows={rows}
      columns={columns}
      loading={loading}
      placeholder={!configuredColumns.length ? (
        <WidgetState description={t('dashboard.configureDisplayFieldsFirst')} />
      ) : undefined}
      rowKey={(record, index) =>
        record.id || record.key || index?.toString() || '0'
      }
      expandable={{
        expandedRowKeys,
        onExpandedRowsChange: (keys) => {
          const latest = keys[keys.length - 1];
          setExpandedRowKeys(latest ? [latest] : []);
        },
        expandedRowRender: (record) => <EventTableDetail record={record} />,
      }}
    />
  );
};

export default EventTable;
