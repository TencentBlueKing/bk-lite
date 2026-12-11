'use client';

import React, { useEffect, useState } from 'react';
import { Button, Form, Input, Select, Space, Spin, message } from 'antd';
import { MinusCircleOutlined, PlusOutlined } from '@ant-design/icons';
import useIntegrationApi from '@/app/monitor/api/integration';
import { useTranslation } from '@/utils/i18n';

interface SqlCollectEditorProps {
  pluginId: string;
}

const emptyQuery = () => ({
  query_id: '',
  sql: '',
  label_columns: '',
  metrics: [{ metric_id: '', value_column: '', metric_type: 'gauge', display_name: '', help: '' }]
});

const toForm = (queries: any[] = []) =>
  queries.map((query) => ({
    query_id: query.query_id || '',
    sql: query.sql || '',
    label_columns: Array.isArray(query.label_columns) ? query.label_columns.join(', ') : '',
    metrics: (query.metrics || []).map((metric: any) => ({
      metric_id: metric.metric_id || '',
      value_column: metric.value_column || '',
      metric_type: metric.metric_type || 'gauge',
      display_name: metric.display_name || '',
      help: metric.help || ''
    }))
  }));

const toPayload = (queries: any[] = []) => ({
  queries: queries.map((query) => ({
    query_id: (query.query_id || '').trim(),
    sql: query.sql || '',
    label_columns: String(query.label_columns || '')
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean),
    metrics: (query.metrics || []).map((metric: any) => ({
      metric_id: (metric.metric_id || '').trim(),
      value_column: (metric.value_column || '').trim(),
      metric_type: metric.metric_type || 'gauge',
      display_name: (metric.display_name || '').trim(),
      help: (metric.help || '').trim()
    }))
  }))
});

const SqlCollectEditor = ({ pluginId }: SqlCollectEditorProps) => {
  const { t } = useTranslation();
  const { getSqlCollectTemplate, updateSqlCollectTemplate } = useIntegrationApi();
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [dbType, setDbType] = useState('');

  useEffect(() => {
    if (!pluginId) return;
    const load = async () => {
      setLoading(true);
      try {
        const data = await getSqlCollectTemplate(pluginId);
        setDbType(data?.db_type || '');
        form.setFieldsValue({ queries: toForm(data?.queries).length ? toForm(data?.queries) : [emptyQuery()] });
      } catch (error: any) {
        message.error(error?.message || t('common.operationFailed'));
      } finally {
        setLoading(false);
      }
    };
    load();
  }, [pluginId]);

  const handleSave = async () => {
    const values = await form.validateFields();
    setSaving(true);
    try {
      const data = await updateSqlCollectTemplate(pluginId, toPayload(values.queries));
      setDbType(data?.db_type || dbType);
      form.setFieldsValue({ queries: toForm(data?.queries) });
      message.success(t('monitor.integrations.collectSaveSuccess'));
    } catch (error: any) {
      message.error(error?.message || t('common.operationFailed'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Spin spinning={loading}>
      <div className="px-[10px] h-[calc(100vh-270px)] overflow-y-auto">
        <div className="mb-4">
          <div className="mb-2 text-[20px] font-semibold text-[var(--color-text-1)]">
            {t('monitor.integrations.collect')}
          </div>
          <div className="text-[14px] text-[var(--color-text-2)]">
            {t('monitor.integrations.sqlTemplateHint')}
            {dbType ? ` (${dbType})` : ''}
          </div>
        </div>
        <Form form={form} layout="vertical" initialValues={{ queries: [emptyQuery()] }}>
          <Form.List name="queries">
            {(queryFields, { add, remove }) => (
              <div className="flex flex-col gap-4">
                {queryFields.map((queryField) => (
                  <div key={queryField.key} className="rounded-md border border-[var(--color-border)] p-4">
                    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                      <div>
                        <Form.Item
                          label={t('monitor.integrations.sqlQueryId', '查询标识')}
                          name={[queryField.name, 'query_id']}
                          rules={[{ required: true, message: t('common.required') }]}
                        >
                          <Input placeholder="pending" />
                        </Form.Item>
                        <Form.Item
                          label="SQL"
                          name={[queryField.name, 'sql']}
                          rules={[{ required: true, message: t('common.required') }]}
                        >
                          <Input.TextArea rows={8} placeholder="SELECT region, pending_count FROM orders" />
                        </Form.Item>
                      </div>
                      <div>
                        <Form.Item
                          label={t('monitor.integrations.sqlLabelColumns', '标签列')}
                          name={[queryField.name, 'label_columns']}
                        >
                          <Input placeholder="region, service" />
                        </Form.Item>
                        <Form.List name={[queryField.name, 'metrics']}>
                          {(metricFields, metricOps) => (
                            <div className="flex flex-col gap-3">
                              {metricFields.map((metricField) => (
                                <div key={metricField.key} className="rounded border border-[var(--color-border)] p-3">
                                  <div className="grid grid-cols-2 gap-3">
                                    <Form.Item
                                      label={t('monitor.integrations.sqlMetricId', '指标标识')}
                                      name={[metricField.name, 'metric_id']}
                                      rules={[{ required: true, message: t('common.required') }]}
                                    >
                                      <Input placeholder="pending_orders" />
                                    </Form.Item>
                                    <Form.Item
                                      label={t('monitor.integrations.sqlValueColumn', '数值列')}
                                      name={[metricField.name, 'value_column']}
                                      rules={[{ required: true, message: t('common.required') }]}
                                    >
                                      <Input placeholder="pending_count" />
                                    </Form.Item>
                                    <Form.Item
                                      label={t('monitor.integrations.sqlMetricType', '类型')}
                                      name={[metricField.name, 'metric_type']}
                                    >
                                      <Select
                                        options={[
                                          { value: 'gauge', label: 'gauge' },
                                          { value: 'counter', label: 'counter' }
                                        ]}
                                      />
                                    </Form.Item>
                                    <Form.Item
                                      label={t('monitor.integrations.sqlDisplayName', '展示名')}
                                      name={[metricField.name, 'display_name']}
                                    >
                                      <Input />
                                    </Form.Item>
                                  </div>
                                  <Form.Item
                                    label={t('monitor.integrations.sqlHelp', '说明')}
                                    name={[metricField.name, 'help']}
                                  >
                                    <Input />
                                  </Form.Item>
                                  <Button
                                    type="text"
                                    icon={<MinusCircleOutlined />}
                                    onClick={() => metricOps.remove(metricField.name)}
                                  >
                                    {t('common.delete')}
                                  </Button>
                                </div>
                              ))}
                              <Button
                                type="dashed"
                                icon={<PlusOutlined />}
                                onClick={() => metricOps.add({ metric_type: 'gauge' })}
                              >
                                {t('monitor.integrations.sqlAddMetric', '添加指标')}
                              </Button>
                            </div>
                          )}
                        </Form.List>
                      </div>
                    </div>
                    <div className="mt-2 text-right">
                      <Button type="text" danger onClick={() => remove(queryField.name)}>
                        {t('monitor.integrations.sqlRemoveQuery', '删除这条查询')}
                      </Button>
                    </div>
                  </div>
                ))}
                <Button type="dashed" icon={<PlusOutlined />} onClick={() => add(emptyQuery())}>
                  {t('monitor.integrations.sqlAddQuery', '添加查询')}
                </Button>
              </div>
            )}
          </Form.List>
          <Space className="mt-4">
            <Button type="primary" loading={saving} onClick={handleSave}>
              {t('common.save')}
            </Button>
          </Space>
        </Form>
      </div>
    </Spin>
  );
};

export default SqlCollectEditor;
