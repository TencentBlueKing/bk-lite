'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Spin, Tag, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import CompactEmptyState from '@/components/compact-empty-state';
import CustomTable from '@/components/custom-table';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import HttpMethodBadge from '@/components/http-method-badge';
import TopSection from '@/components/top-section';
import { useSettingsApi } from '@/app/system-manager/api/settings';
import {
  filterOpenApiRows,
  flattenOpenApiCatalog,
  formatAuthHeaderPlainText,
  injectDescriptionKey,
  OPENAPI_GATEWAY_PREFIX,
  resolveOpenApiServiceLabel,
  type OpenAPIDocRow,
} from '@/app/system-manager/utils/openapiDocs';
import { exportOpenApiDocsToPdf } from '@/app/system-manager/utils/exportOpenApiDocsPdf';
import { useTranslation } from '@/utils/i18n';
import OpenApiDocsDetail from './OpenApiDocsDetail';
import OpenApiDocsToolbar from './OpenApiDocsToolbar';

const renderMethodBadge = (method: string, kind: OpenAPIDocRow['kind']) => {
  if (kind === 'external') {
    return (
      <Tag className="m-0 inline-flex h-[22px] w-[52px] items-center justify-center font-mono text-[11px] font-semibold">
        EXT
      </Tag>
    );
  }
  return <HttpMethodBadge method={method} />;
};

const formatSummary = (rawSummary: string, kind: OpenAPIDocRow['kind'], fallback: string) => {
  const summary = rawSummary || (kind === 'external' ? fallback : '--');
  const match = summary.match(/^([^(（]+)[(（]([^)）]+)[)）]?$/);
  if (match) {
    const title = match[1].trim();
    const note = match[2].trim();
    return { title, note, full: summary };
  }
  return { title: summary, note: '', full: summary };
};

const OpenApiDocsPage: React.FC = () => {
  const { t } = useTranslation();
  const { fetchOpenApiDocs } = useSettingsApi();
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState('');
  const [appliedQuery, setAppliedQuery] = useState('');
  const [serviceFilter, setServiceFilter] = useState<string>('all');
  const [methodFilter, setMethodFilter] = useState<string>('ALL');
  const [kindFilter, setKindFilter] = useState<string>('all');
  const [rows, setRows] = useState<OpenAPIDocRow[]>([]);
  const [selectedKey, setSelectedKey] = useState<string>('');
  const [pagination, setPagination] = useState({ current: 1, pageSize: 20, total: 0 });
  const [activeDetailTab, setActiveDetailTab] = useState<string>('params');
  const [exporting, setExporting] = useState(false);

  const loadData = async () => {
    setLoading(true);
    try {
      const catalog = await fetchOpenApiDocs();
      setRows(flattenOpenApiCatalog(catalog));
    } catch {
      message.error(t('common.fetchFailed'));
      setRows([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadData();
  }, []);

  const serviceLabel = (service: string) => resolveOpenApiServiceLabel(service, t);

  const serviceOptions = useMemo(() => {
    const services = Array.from(new Set(rows.map((row) => row.service)));
    const options = services
      .map((srv) => ({ label: serviceLabel(srv), value: srv }))
      .sort((left, right) => left.label.localeCompare(right.label));
    return [
      { label: t('system.settings.openapiDocs.allServices'), value: 'all' },
      ...options,
    ];
  }, [rows, t]);

  const methodOptions = useMemo(() => {
    const methods = Array.from(
      new Set(rows.map((row) => row.method.toUpperCase()).filter(Boolean))
    ).sort();
    return [
      { label: t('system.settings.openapiDocs.allMethods'), value: 'ALL' },
      ...methods.map((m) => ({ label: m, value: m })),
    ];
  }, [rows, t]);

  const kindOptions = useMemo(
    () => [
      { label: t('system.settings.openapiDocs.allKinds'), value: 'all' },
      { label: t('system.settings.openapiDocs.internal'), value: 'internal' },
      { label: t('system.settings.openapiDocs.external'), value: 'external' },
    ],
    [t]
  );

  const filteredRows = useMemo(
    () =>
      filterOpenApiRows(rows, {
        query: appliedQuery,
        service: serviceFilter,
        method: methodFilter,
        kind: kindFilter,
        serviceLabel,
      }),
    [rows, appliedQuery, serviceFilter, methodFilter, kindFilter, t]
  );

  useEffect(() => {
    setPagination((prev) => ({ ...prev, current: 1, total: filteredRows.length }));
  }, [filteredRows.length, appliedQuery, serviceFilter, methodFilter, kindFilter]);

  const pagedRows = useMemo(() => {
    const start = (pagination.current - 1) * pagination.pageSize;
    return filteredRows.slice(start, start + pagination.pageSize);
  }, [filteredRows, pagination.current, pagination.pageSize]);

  useEffect(() => {
    if (!pagedRows.length) {
      setSelectedKey('');
      return;
    }
    if (!pagedRows.some((row) => row.key === selectedKey)) {
      setSelectedKey(pagedRows[0].key);
    }
  }, [pagedRows, selectedKey]);

  const selectedRow = useMemo(
    () => filteredRows.find((row) => row.key === selectedKey),
    [filteredRows, selectedKey]
  );

  const handleResetFilters = () => {
    setQuery('');
    setAppliedQuery('');
    setServiceFilter('all');
    setMethodFilter('ALL');
    setKindFilter('all');
  };

  const handleExportPdf = async () => {
    if (!filteredRows.length) {
      message.warning(t('system.settings.openapiDocs.empty'));
      return;
    }
    setExporting(true);
    await new Promise<void>((resolve) => {
      requestAnimationFrame(() => {
        requestAnimationFrame(() => resolve());
      });
    });
    try {
      await exportOpenApiDocsToPdf(
        filteredRows.map((row) => ({ ...row, service: serviceLabel(row.service) })),
        {
          title: t('system.settings.openapiDocs.title'),
          catalog: t('system.settings.openapiDocs.catalog'),
          generatedAt: new Date().toLocaleString(),
          totalCount: t('system.settings.openapiDocs.totalCount', undefined, {
            count: filteredRows.length,
          }),
          kind: t('system.settings.openapiDocs.kind'),
          authHeader: t('system.settings.openapiDocs.authHeader'),
          authHeaderDesc: formatAuthHeaderPlainText(
            t('system.settings.openapiDocs.authHeaderDesc'),
            t('system.settings.openapiDocs.authHeaderKeyHint'),
            t('system.settings.openapiDocs.authHeaderKeyPath'),
          ),
          internal: t('system.settings.openapiDocs.internal'),
          external: t('system.settings.openapiDocs.external'),
          service: t('system.settings.openapiDocs.service'),
          method: t('system.settings.openapiDocs.method'),
          path: t('system.settings.openapiDocs.path'),
          summary: t('system.settings.openapiDocs.summary'),
          fieldName: t('system.settings.openapiDocs.fieldName'),
          fieldType: t('system.settings.openapiDocs.fieldType'),
          required: t('system.settings.openapiDocs.required'),
          range: t('system.settings.openapiDocs.range'),
          default: t('system.settings.openapiDocs.default'),
          choices: t('system.settings.openapiDocs.choices'),
          yes: t('system.settings.openapiDocs.yes'),
          no: t('system.settings.openapiDocs.no'),
          noParams: t('system.settings.openapiDocs.noParams'),
          requestSchema: t('system.settings.openapiDocs.requestSchema'),
          responseSchema: t('system.settings.openapiDocs.responseSchema'),
          responseExample: t('system.settings.openapiDocs.responseExample'),
          noResponseSchema: t('system.settings.openapiDocs.noResponseSchema'),
          noResponseFields: t('system.settings.openapiDocs.noResponseFields'),
          entryPrefix: t('system.settings.openapiDocs.entryPrefix'),
          docUrl: t('system.settings.openapiDocs.docUrl'),
          noDocUrl: t('system.settings.openapiDocs.noDocUrl'),
          externalDocHint: t('system.settings.openapiDocs.externalDocHint'),
          permissionControl: t('system.settings.openapiDocs.permissionControl'),
          unrestricted: t('system.settings.openapiDocs.unrestricted'),
          orgScope: t('system.settings.openapiDocs.orgScope'),
          tabExample: t('system.settings.openapiDocs.tabExample'),
          examplePersonal: t('system.settings.openapiDocs.examplePersonal'),
          exampleSystem: t('system.settings.openapiDocs.exampleSystem'),
          origin: window.location.origin,
          inject: (value) => t(injectDescriptionKey(value)),
        });
      message.success(t('common.exportSuccess'));
    } catch {
      message.error(t('common.exportFailed'));
    } finally {
      setExporting(false);
    }
  };

  const hasActiveFilters =
    Boolean(appliedQuery) || serviceFilter !== 'all' || methodFilter !== 'ALL' || kindFilter !== 'all';

  const columns: ColumnsType<OpenAPIDocRow> = [
    {
      title: t('system.settings.openapiDocs.method'),
      dataIndex: 'method',
      key: 'method',
      width: 80,
      render: (method: string, row) => (
        <div className="relative flex items-center pl-1">
          {row.key === selectedKey ? (
            <span className="absolute -left-2 top-0.5 bottom-0.5 w-[3px] rounded-r bg-[var(--color-primary)]" />
          ) : null}
          {renderMethodBadge(method, row.kind)}
        </div>
      ),
    },
    {
      title: t('system.settings.openapiDocs.path'),
      dataIndex: 'path',
      key: 'path',
      width: 220,
      ellipsis: { showTitle: false },
      render: (path: string) => {
        const prefix = OPENAPI_GATEWAY_PREFIX;
        const hasPrefix = path.startsWith(prefix);
        const subPath = hasPrefix ? path.slice(prefix.length) : path;
        return (
          <div className="flex min-w-0 w-full items-center overflow-hidden font-mono text-xs">
            {hasPrefix ? (
              <span className="shrink-0 select-none text-[11px] text-[var(--color-text-4)]">
                {prefix}
              </span>
            ) : null}
            <EllipsisWithTooltip
              text={subPath}
              tooltip={path}
              className="min-w-0 flex-1 truncate font-medium text-[var(--color-text-1)] group-hover:text-[var(--color-primary)]"
              getPopupContainer={() => document.body}
            />
          </div>
        );
      },
    },
    {
      title: t('system.settings.openapiDocs.service'),
      dataIndex: 'service',
      key: 'service',
      width: 112,
      ellipsis: { showTitle: false },
      render: (service: string) => (
        <EllipsisWithTooltip
          text={serviceLabel(service)}
          className="w-full truncate whitespace-nowrap text-xs text-[var(--color-text-1)]"
          getPopupContainer={() => document.body}
        />
      ),
    },
    {
      title: t('system.settings.openapiDocs.summary'),
      dataIndex: 'summary',
      key: 'summary',
      width: 400,
      ellipsis: { showTitle: false },
      render: (summary: string, row) => {
        const { title, note, full } = formatSummary(
          summary,
          row.kind,
          t('system.settings.openapiDocs.external')
        );
        const node = (
          <>
            <span className="text-[var(--color-text-1)]">{title}</span>
            {note ? (
              <span className="ml-1 text-[11px] text-[var(--color-text-3)]">
                ({note})
              </span>
            ) : null}
          </>
        );
        return (
          <EllipsisWithTooltip
            text={node}
            tooltip={full}
            className="w-full truncate text-xs"
            getPopupContainer={() => document.body}
          />
        );
      },
    },
  ];

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 overflow-hidden">
      <div className="shrink-0">
        <TopSection
          title={t('system.settings.openapiDocs.title')}
          content={t('system.settings.openapiDocs.content')}
        />
      </div>

      <section className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
        <OpenApiDocsToolbar
          query={query}
          onQueryChange={setQuery}
          onSearch={(value) => {
            setQuery(value);
            setAppliedQuery(value);
          }}
          serviceFilter={serviceFilter}
          onServiceFilterChange={setServiceFilter}
          methodFilter={methodFilter}
          onMethodFilterChange={setMethodFilter}
          kindFilter={kindFilter}
          onKindFilterChange={setKindFilter}
          serviceOptions={serviceOptions}
          methodOptions={methodOptions}
          kindOptions={kindOptions}
          hasActiveFilters={hasActiveFilters}
          onResetFilters={handleResetFilters}
          exporting={exporting}
          loading={loading}
          filteredCount={filteredRows.length}
          onExport={() => void handleExportPdf()}
          onRefresh={() => void loadData()}
        />

        <div className="flex min-h-0 flex-1 gap-4">
          <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-md border border-[var(--color-border-1)] bg-[var(--color-bg)] p-2">
            <div className="min-h-0 flex-1">
              <Spin
                spinning={loading || exporting}
                wrapperClassName="h-full [&>.ant-spin-container]:h-full"
                tip={exporting ? t('system.settings.openapiDocs.exportingPdf') : undefined}
              >
                <CustomTable<OpenAPIDocRow>
                  rowKey="key"
                  size="small"
                  columns={columns}
                  dataSource={pagedRows}
                  autoScrollX={false}
                  pagination={{
                    current: pagination.current,
                    pageSize: pagination.pageSize,
                    total: filteredRows.length,
                    showSizeChanger: true,
                    pageSizeOptions: ['10', '20', '50', '100'],
                    onChange: (page, pageSize) => {
                      const targetPage = pageSize === pagination.pageSize ? page : 1;
                      setPagination({ current: targetPage, pageSize, total: filteredRows.length });
                    },
                  }}
                  locale={{
                    emptyText: (
                      <CompactEmptyState description={t('system.settings.openapiDocs.empty')} />
                    ),
                  }}
                  rowClassName={(row) =>
                    `group cursor-pointer transition-colors ${
                      row.key === selectedKey
                        ? '!bg-[var(--color-primary-bg-active)]'
                        : 'hover:bg-[var(--color-fill-1)]'
                    }`
                  }
                  onRow={(row) => ({
                    onClick: () => setSelectedKey(row.key),
                  })}
                />
              </Spin>
            </div>
          </div>

          <OpenApiDocsDetail
            selectedRow={selectedRow}
            activeTab={activeDetailTab}
            onTabChange={setActiveDetailTab}
          />
        </div>
      </section>
    </div>
  );
};

export default OpenApiDocsPage;
