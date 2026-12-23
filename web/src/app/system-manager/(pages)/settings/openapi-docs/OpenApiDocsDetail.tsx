'use client';

import React, { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { Button, Tabs, Tag } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  ApiOutlined,
  CodeOutlined,
  CopyOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';
import CodeSnippet from '@/components/code-snippet';
import CompactEmptyState from '@/components/compact-empty-state';
import CustomTable from '@/components/custom-table';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import HttpEndpointDisplay from '@/components/http-endpoint-display';
import SourceOriginBadge from '@/components/source-origin-badge';
import { useCopy } from '@/hooks/useCopy';
import {
  fieldHasRange,
  flattenSchemaFields,
  formatChoicesDisplay,
  formatFieldRange,
  formatSchemaType,
  formatSchemaValue,
  documentedExamples,
  generateCurlCommand,
  generateSamplePayload,
  generateSchemaExample,
  injectDescriptionKey,
  OPENAPI_SECRET_KEY_HREF,
  resolveOpenApiServiceLabel,
  schemaHasDefault,
  splitLinkPlaceholder,
  type OpenAPIDocRow,
  type OpenAPISchemaFieldRow,
} from '@/app/system-manager/utils/openapiDocs';
import { useTranslation } from '@/utils/i18n';

const DETAIL_SNIPPET_CLASS = '!rounded-lg !px-3.5 !py-2.5 [&_pre]:!leading-5';

interface OpenApiDocsDetailProps {
  /** 嵌入表单时使用父容器宽度；文档主页面保持侧栏布局。 */
  embedded?: boolean;
  selectedRow?: OpenAPIDocRow;
  activeTab: string;
  onTabChange: (key: string) => void;
}

const OpenApiDocsDetail: React.FC<OpenApiDocsDetailProps> = ({
  selectedRow,
  embedded = false,
  activeTab,
  onTabChange,
}) => {
  const { t } = useTranslation();
  const { copy } = useCopy();
  const [origin, setOrigin] = useState('');

  useEffect(() => {
    setOrigin(window.location.origin);
  }, []);

  const requestSchemaRows = useMemo(() => {
    if (!selectedRow?.requestSchema) return [];
    return flattenSchemaFields(selectedRow.requestSchema);
  }, [selectedRow]);

  const responseSchemaRows = useMemo(() => {
    if (!selectedRow?.responseSchema) return [];
    return flattenSchemaFields(selectedRow.responseSchema);
  }, [selectedRow]);

  const schemaColumns = useMemo(() => {
    const allRows = [...requestSchemaRows, ...responseSchemaRows];
    const columns: ColumnsType<OpenAPISchemaFieldRow> = [
      {
        title: t('system.settings.openapiDocs.fieldName'),
        dataIndex: 'name',
        key: 'name',
        width: 176,
        render: (name: string, record) => (
          <div className="min-w-0 py-0.5">
            <div className="flex min-w-0 items-center gap-1.5">
              <EllipsisWithTooltip
                text={name}
                className="min-w-0 flex-1 truncate whitespace-nowrap font-mono text-xs font-semibold text-[var(--color-text-1)]"
              />
              {record.required && (
                <span className="text-[10px] font-bold leading-none text-[var(--color-fail)]">*</span>
              )}
            </div>
            {record.schema.description ? (
              <div className="mt-0.5 whitespace-normal text-[11px] leading-4 text-[var(--color-text-3)]">
                {record.schema.description}
              </div>
            ) : null}
          </div>
        ),
      },
      {
        title: t('system.settings.openapiDocs.fieldType'),
        key: 'type',
        width: 120,
        render: (_, record) => {
          const typeLabel = formatSchemaType(record.schema);
          return (
            <Tag
              title={typeLabel}
              className="m-0 max-w-full truncate border-0 bg-[var(--color-fill-2)] font-mono text-[11px] text-[var(--color-text-2)]"
            >
              {typeLabel}
            </Tag>
          );
        },
      },
      {
        title: t('system.settings.openapiDocs.required'),
        dataIndex: 'required',
        key: 'required',
        width: 52,
        render: (required: boolean) =>
          required ? (
            <span className="text-xs font-medium text-[var(--color-fail)]">
              {t('system.settings.openapiDocs.yes')}
            </span>
          ) : (
            <span className="text-xs text-[var(--color-text-3)]">{t('system.settings.openapiDocs.no')}</span>
          ),
      },
    ];

    if (allRows.some((row) => fieldHasRange(row.schema))) {
      columns.push({
        title: t('system.settings.openapiDocs.range'),
        key: 'range',
        width: 64,
        render: (_, record) => (
          <span className="whitespace-nowrap font-mono text-xs text-[var(--color-text-3)]">
            {formatFieldRange(record.schema) || '--'}
          </span>
        ),
      });
    }

    columns.push(
      {
        title: t('system.settings.openapiDocs.default'),
        key: 'default',
        width: 88,
        ellipsis: true,
        render: (_, record) => (
          <EllipsisWithTooltip
            text={schemaHasDefault(record.schema) ? formatSchemaValue(record.schema.default) : '--'}
            className="w-full truncate font-mono text-xs text-[var(--color-text-3)]"
          />
        ),
      },
      {
        title: t('system.settings.openapiDocs.choices'),
        key: 'choices',
        width: 52,
        ellipsis: true,
        render: (_, record) => (
          <EllipsisWithTooltip
            text={formatChoicesDisplay(record.schema.enum)}
            className="w-full truncate text-xs text-[var(--color-text-3)]"
          />
        ),
      },
    );

    return columns;
  }, [requestSchemaRows, responseSchemaRows, t]);

  const samplePayload = useMemo(() => {
    if (!selectedRow?.requestSchema) return null;
    return generateSamplePayload(selectedRow.requestSchema);
  }, [selectedRow]);

  const requestExamples = useMemo(() => {
    if (!selectedRow?.requestSchema) return [];
    return documentedExamples(selectedRow.requestSchema);
  }, [selectedRow]);

  const exampleLabel = (payload: Record<string, unknown>, index: number): string => {
    if ('file_keys' in payload) {
      return payload.target_source === 'node_mgmt'
        ? t('system.settings.openapiDocs.exampleUploadedFileNode')
        : t('system.settings.openapiDocs.exampleUploadedFile');
    }
    if ('source_node_ids' in payload) return t('system.settings.openapiDocs.exampleNodeSource');
    if ('source_target_ids' in payload) return t('system.settings.openapiDocs.exampleTargetSource');
    return `${t('system.settings.openapiDocs.samplePayload')} ${index + 1}`;
  };

  const responseExample = useMemo(() => {
    if (!selectedRow?.responseSchema) return null;
    return generateSchemaExample(selectedRow.responseSchema);
  }, [selectedRow]);

  const curlExamples = useMemo(() => {
    if (!selectedRow || selectedRow.kind === 'external') {
      return { personal: '', system: '' };
    }
    return {
      personal: generateCurlCommand(selectedRow, 'personal', origin),
      system: generateCurlCommand(selectedRow, 'system', origin),
    };
  }, [origin, selectedRow]);

  const [authKeyHintBefore, authKeyHintAfter] = splitLinkPlaceholder(
    t('system.settings.openapiDocs.authHeaderKeyHint'),
  );

  const renderSchemaTable = (rows: OpenAPISchemaFieldRow[], emptyText: string) => (
    <div className="pt-2">
      {rows.length === 0 ? (
        <div className="rounded border border-dashed border-[var(--color-border-1)] p-6 text-center text-xs text-[var(--color-text-3)]">
          {emptyText}
        </div>
      ) : (
        <CustomTable
          rowKey="name"
          size="small"
          pagination={false}
          autoScrollX={false}
          columns={schemaColumns}
          dataSource={rows}
          className="rounded border border-[var(--color-border-1)]"
        />
      )}
    </div>
  );

  return (
    <aside className={`flex ${embedded ? 'w-full min-w-0' : 'w-[min(32rem,44%)] shrink-0'} flex-col overflow-hidden rounded-md border border-[var(--color-border-1)] bg-[var(--color-bg)]`}>
      {!selectedRow ? (
        <div className="flex h-full items-center justify-center p-8">
          <CompactEmptyState description={t('system.settings.openapiDocs.selectRow')} />
        </div>
      ) : (
        <div className="flex h-full flex-col overflow-hidden">
          <div className="shrink-0 border-b border-[var(--color-border-1)] bg-[var(--color-fill-1)] px-4 py-3">
            <div className={embedded ? 'flex items-center gap-2' : undefined}>
              <div className="flex shrink-0 flex-wrap items-center gap-2">
                <Tag className="m-0 text-xs">
                  {resolveOpenApiServiceLabel(selectedRow.service, t)}
                </Tag>
                <SourceOriginBadge
                  kind={selectedRow.kind === 'internal' ? 'builtin' : 'external'}
                  label={
                    selectedRow.kind === 'internal'
                      ? t('system.settings.openapiDocs.internal')
                      : t('system.settings.openapiDocs.external')
                  }
                />
              </div>

              <div className={embedded ? 'min-w-0 flex-1' : 'mt-2'}>
                {selectedRow.kind === 'external' ? (
                  <div className="flex items-center gap-2 rounded-md border border-[var(--color-border-1)] bg-[var(--color-bg)] px-3 py-1.5">
                    <span className="min-w-0 flex-1 break-all font-mono text-xs font-semibold text-[var(--color-primary)]">
                      {selectedRow.path}
                    </span>
                    <Button
                      type="text"
                      size="small"
                      icon={<CopyOutlined />}
                      aria-label={t('system.settings.openapiDocs.copyPath')}
                      onClick={() => copy(selectedRow.path)}
                    />
                  </div>
                ) : (
                  <HttpEndpointDisplay
                    method={selectedRow.method}
                    endpoint={selectedRow.path}
                    className="border-[var(--color-border-1)] bg-[var(--color-bg)]"
                    endpointClassName="text-xs"
                  />
                )}
              </div>
            </div>

            {selectedRow.summary ? (
              <p className="mb-0 mt-1.5 text-xs leading-relaxed text-[var(--color-text-2)]">
                {selectedRow.summary}
              </p>
            ) : null}
          </div>

          {selectedRow.kind === 'external' ? (
            <div className="min-h-0 flex-1 overflow-auto px-4 py-3">
              <div className="space-y-4">
                <p className="text-xs leading-relaxed text-[var(--color-text-2)]">
                  {t('system.settings.openapiDocs.externalDocHint')}
                </p>
                <div>
                  <div className="mb-1 text-xs font-medium text-[var(--color-text-2)]">
                    {t('system.settings.openapiDocs.entryPrefix')}
                  </div>
                  <CodeSnippet
                    value={selectedRow.path}
                    copyable
                    className={DETAIL_SNIPPET_CLASS}
                  />
                </div>
                <div>
                  <div className="mb-1 text-xs font-medium text-[var(--color-text-2)]">
                    {t('system.settings.openapiDocs.docUrl')}
                  </div>
                  {selectedRow.docUrl ? (
                    <CodeSnippet
                      value={selectedRow.docUrl}
                      copyable
                      className={DETAIL_SNIPPET_CLASS}
                    />
                  ) : (
                    <CompactEmptyState
                      description={t('system.settings.openapiDocs.noDocUrl')}
                    />
                  )}
                </div>
              </div>
            </div>
          ) : (
              <Tabs
                activeKey={activeTab}
                onChange={onTabChange}
                className="flex min-h-0 flex-1 flex-col overflow-hidden px-4 [&>.ant-tabs-nav]:mb-0 [&>.ant-tabs-nav]:pt-1 [&>.ant-tabs-content-holder]:min-h-0 [&>.ant-tabs-content-holder]:flex-1 [&>.ant-tabs-content-holder]:overflow-auto [&_.ant-tabs-content]:h-full"
                items={[
                  {
                    key: 'params',
                    label: (
                      <span className="flex items-center gap-1 text-xs">
                        <ApiOutlined />
                        <span>{t('system.settings.openapiDocs.tabParams')}</span>
                        {requestSchemaRows.length > 0 && (
                          <span className="ml-1 rounded-full bg-[var(--color-fill-2)] px-1.5 py-0.2 text-[10px] text-[var(--color-text-3)]">
                            {requestSchemaRows.length}
                          </span>
                        )}
                      </span>
                    ),
                    children: renderSchemaTable(
                      requestSchemaRows,
                      t('system.settings.openapiDocs.noParams'),
                    ),
                  },
                  {
                    key: 'response',
                    label: (
                      <span className="flex items-center gap-1 text-xs">
                        <CodeOutlined />
                        <span>{t('system.settings.openapiDocs.tabResponse')}</span>
                        {responseSchemaRows.length > 0 && (
                          <span className="ml-1 rounded-full bg-[var(--color-fill-2)] px-1.5 py-0.2 text-[10px] text-[var(--color-text-3)]">
                            {responseSchemaRows.length}
                          </span>
                        )}
                      </span>
                    ),
                    children: selectedRow.responseSchema ? (
                      <div className="space-y-3 pb-3">
                        {renderSchemaTable(
                          responseSchemaRows,
                          t('system.settings.openapiDocs.noResponseFields'),
                        )}
                        <div>
                          <div className="mb-1 text-xs font-medium text-[var(--color-text-2)]">
                            {t('system.settings.openapiDocs.responseExample')}
                          </div>
                          <CodeSnippet
                            value={JSON.stringify(responseExample, null, 2) ?? 'null'}
                            copyable
                            className={DETAIL_SNIPPET_CLASS}
                          />
                        </div>
                      </div>
                    ) : (
                      <div className="pt-2">
                        <div className="rounded border border-dashed border-[var(--color-border-1)] p-6 text-center text-xs text-[var(--color-text-3)]">
                          {t('system.settings.openapiDocs.noResponseSchema')}
                        </div>
                      </div>
                    ),
                  },
                  {
                    key: 'example',
                    label: (
                      <span className="flex items-center gap-1 text-xs">
                        <CopyOutlined />
                        <span>{t('system.settings.openapiDocs.tabExample')}</span>
                      </span>
                    ),
                    children: (
                      <div className="space-y-3 pt-2 pb-3">
                        <div>
                          <div className="mb-1 text-xs font-medium text-[var(--color-text-2)]">
                            {t('system.settings.openapiDocs.examplePersonal')}
                          </div>
                          <CodeSnippet
                            value={curlExamples.personal}
                            copyable
                            className={DETAIL_SNIPPET_CLASS}
                          />
                        </div>
                        <div>
                          <div className="mb-1 text-xs font-medium text-[var(--color-text-2)]">
                            {t('system.settings.openapiDocs.exampleSystem')}
                          </div>
                          <CodeSnippet
                            value={curlExamples.system}
                            copyable
                            className={DETAIL_SNIPPET_CLASS}
                          />
                        </div>

                        {(requestExamples.length ? requestExamples : samplePayload ? [samplePayload] : []).map(
                          (payload, index) => (
                            <div key={`${exampleLabel(payload, index)}-${index}`}>
                              <div className="mb-1 text-xs font-medium text-[var(--color-text-2)]">
                                {requestExamples.length
                                  ? exampleLabel(payload, index)
                                  : t('system.settings.openapiDocs.samplePayload')}
                              </div>
                              <CodeSnippet
                                value={JSON.stringify(payload, null, 2)}
                                copyable
                                className={DETAIL_SNIPPET_CLASS}
                              />
                              {selectedRow && index > 0 ? (
                                <div className="mt-2">
                                  <div className="mb-1 text-xs font-medium text-[var(--color-text-2)]">
                                    {t('system.settings.openapiDocs.examplePersonal')}
                                  </div>
                                  <CodeSnippet
                                    value={generateCurlCommand(selectedRow, 'personal', origin, payload)}
                                    copyable
                                    className={DETAIL_SNIPPET_CLASS}
                                  />
                                </div>
                              ) : null}
                            </div>
                          ),
                        )}
                      </div>
                    ),
                  },
                  {
                    key: 'security',
                    label: (
                      <span className="flex items-center gap-1 text-xs">
                        <SafetyCertificateOutlined />
                        <span>{t('system.settings.openapiDocs.tabSecurity')}</span>
                      </span>
                    ),
                    children: (
                      <div className="space-y-4 pt-2">
                        <div className="rounded-lg border border-[var(--color-border-1)] bg-[var(--color-fill-1)]/40 p-3.5">
                          <div className="mb-1 text-xs font-semibold text-[var(--color-text-1)]">
                            {t('system.settings.openapiDocs.permissionControl')}
                          </div>
                          <div className="mb-2 text-xs text-[var(--color-text-3)]">
                            {t('system.settings.openapiDocs.permissionDesc')}
                          </div>
                          {selectedRow.permission ? (
                            <Tag className="m-0 border-[var(--color-border-1)] bg-[var(--color-fill-2)] font-mono text-xs font-semibold text-[var(--color-text-1)]">
                              {selectedRow.permission}
                            </Tag>
                          ) : (
                            <span className="text-xs text-[var(--color-text-3)]">
                              {t('system.settings.openapiDocs.unrestricted')}
                            </span>
                          )}
                        </div>

                        <div className="rounded-lg border border-[var(--color-border-1)] bg-[var(--color-fill-1)]/40 p-3.5">
                          <div className="mb-1 text-xs font-semibold text-[var(--color-text-1)]">
                            {t('system.settings.openapiDocs.orgScope')}
                          </div>
                          <div className="text-xs leading-relaxed text-[var(--color-text-3)]">
                            {selectedRow.inject
                              ? t(injectDescriptionKey(selectedRow.inject))
                              : '--'}
                          </div>
                        </div>

                        <div className="rounded-lg border border-[var(--color-border-1)] bg-[var(--color-fill-1)]/40 p-3.5">
                          <div className="mb-1 text-xs font-semibold text-[var(--color-text-1)]">
                            {t('system.settings.openapiDocs.authHeader')}
                          </div>
                          <div className="text-xs leading-relaxed text-[var(--color-text-2)]">
                            {t('system.settings.openapiDocs.authHeaderDesc')}{' '}
                            {authKeyHintBefore}
                            <Link
                              href={OPENAPI_SECRET_KEY_HREF}
                              className="text-[var(--color-primary)] hover:underline"
                            >
                              {t('system.settings.openapiDocs.authHeaderKeyPath')}
                            </Link>
                            {authKeyHintAfter}
                          </div>
                        </div>
                      </div>
                    ),
                  },
                ]}
              />
          )}
        </div>
      )}
    </aside>
  );
};

export default OpenApiDocsDetail;
