'use client';

import PermissionButton from '@/components/permission/PermissionButton';
import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Button, Modal, Space, Tag, Tooltip, message } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useScreenAwareRouter } from '@/console-layout';
import CustomTable from '@/components/custom-table';
import TopSection from '@/components/top-section';
import SearchActionBar from '@/components/search-action-bar';
import PermissionWrapper from '@/components/permission';
import { useSettingApi } from '@/app/alarm/api/settings';
import { NotificationTemplateItem } from '@/app/alarm/types/settings';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useTranslation } from '@/utils/i18n';
import { getNotificationTemplateChannel } from '@/app/alarm/utils/notificationTemplateChannels';
import {
  getNotificationTemplateDeleteErrorKey,
  isNotificationTemplateDeleteDisabled,
} from './notificationTemplateActions';

export default function NotificationTemplatesPage() {
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const [messageApi, messageContextHolder] = message.useMessage();
  const [modalApi, modalContextHolder] = Modal.useModal();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { getNotificationTemplateList, deleteNotificationTemplate } = useSettingApi();
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState('');
  const [items, setItems] = useState<NotificationTemplateItem[]>([]);
  const [pagination, setPagination] = useState({ current: 1, pageSize: 20, total: 0 });
  const channelLabel = useCallback((channelType: string) => {
    const labelKey = getNotificationTemplateChannel(channelType)?.labelKey;
    return labelKey ? t(labelKey) : channelType;
  }, [t]);

  const load = useCallback(async (page = pagination.current, pageSize = pagination.pageSize, name = search) => {
    setLoading(true);
    try {
      const data = await getNotificationTemplateList({ page, page_size: pageSize, name: name || undefined });
      setItems(data.items || []);
      setPagination((current) => ({ ...current, current: page, pageSize, total: data.count || 0 }));
    } catch {
      messageApi.error(t('common.loadFailed'));
    } finally {
      setLoading(false);
    }
  }, [getNotificationTemplateList, pagination.current, pagination.pageSize, search, t]);

  useEffect(() => {
    void load(1, 20, '');
    // API hooks are recreated with the request client; the initial load should run once.
  }, []);

  const remove = (row: NotificationTemplateItem) => {
    modalApi.confirm({
      title: t('settings.notificationTemplate.deleteConfirm'),
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await deleteNotificationTemplate(row.id);
          messageApi.success(t('successfullyDeleted'));
          await load();
        } catch (error: unknown) {
          messageApi.error(t(getNotificationTemplateDeleteErrorKey(error)));
        }
      },
    });
  };

  const columns = useMemo(() => [
    tableColumn('name', t('settings.notificationTemplate.name'), {
      width: 220,
      render: (name: string, row: NotificationTemplateItem) => (
        <Space size={6}>
          <span>{name}</span>
          {row.scope === 'alert_operation' && <Tag color="blue">{t('settings.notificationTemplate.builtin')}</Tag>}
        </Space>
      ),
    }),
    {
      title: t('settings.notificationTemplate.channels'),
      key: 'channels',
      width: 260,
      render: (_: unknown, row: NotificationTemplateItem) => (
        <Space size={[4, 4]} wrap>
          {row.contents.map((content) => (
            <Tag key={content.channel_id ? `channel:${content.channel_id}` : content.channel_type} color={content.channel_type === 'email' ? 'blue' : 'green'}>
              {content.channel_id ? `${channelLabel(content.channel_type)} #${content.channel_id}` : channelLabel(content.channel_type)}
            </Tag>
          ))}
        </Space>
      ),
    },
    tableColumn('scope', t('settings.notificationTemplate.scope'), {
      width: 140,
      render: (scope: string) => scope === 'alert_operation'
        ? t('settings.notificationTemplate.alertOperation')
        : scope === 'single_alert'
          ? t('settings.notificationTemplate.singleAlert')
          : t('settings.notificationTemplate.alertSummary'),
    }),
    tableColumn('assignment_count', t('settings.notificationTemplate.usage'), {
      width: 160,
      render: (count: number, row: NotificationTemplateItem) => row.scope === 'alert_operation'
        ? <Tag color="processing">{t('settings.notificationTemplate.systemEffective')}</Tag>
        : count > 0
          ? <Tag color="processing">{t('settings.notificationTemplate.boundAssignments', undefined, { count })}</Tag>
          : <Tag>{t('settings.notificationTemplate.unused')}</Tag>,
    }),
    tableColumn('updated_at', t('settings.notificationTemplate.updatedAt'), {
      width: 180,
      render: (value: string) => convertToLocalizedTime(value, 'YYYY-MM-DD HH:mm:ss'),
    }),
    {
      title: t('settings.assignActions'),
      key: 'actions',
      width: 240,
      render: (_: unknown, row: NotificationTemplateItem) => (
        <Space>
          {row.scope !== 'alert_operation' && <PermissionButton permission="View"
            type="link"
            size="small"
            onClick={() => router.push('/alarm/settings/alertAssign')}
          >
            {t('settings.notificationTemplate.goToAssignment')}
          </PermissionButton>}
          <PermissionButton permission="Edit"
            type="link"
            size="small"
            disabled={row.is_global || (row.is_builtin && row.scope !== 'alert_operation')}
            onClick={() => router.push(`/alarm/settings/notificationTemplates/${row.id}`)}
          >
            {t('common.edit')}
          </PermissionButton>
          <PermissionWrapper requiredPermissions={['Delete']}>
            <Tooltip title={row.is_builtin
              ? t('settings.notificationTemplate.builtinCannotDelete')
              : row.assignment_count > 0 ? t('settings.notificationTemplate.inUse') : undefined}
            >
              <span>
                <Button
                  type="link"
                  size="small"
                  danger
                  disabled={isNotificationTemplateDeleteDisabled(row)}
                  onClick={() => remove(row)}
                >
                  {t('common.delete')}
                </Button>
              </span>
            </Tooltip>
          </PermissionWrapper>
        </Space>
      ),
    },
  ], [channelLabel, convertToLocalizedTime, router, t]);

  return (
    <>
      {messageContextHolder}
      {modalContextHolder}
      <div className="flex h-full min-h-0 w-full flex-1 flex-col">
      <TopSection
        className="mb-4"
        title={t('settings.notificationTemplate.title')}
        content={t('settings.notificationTemplate.message')}
      />
      <div className="flex min-h-0 flex-1 flex-col rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] p-4">
        <SearchActionBar
          searchProps={{
            placeholder: t('common.search'),
            allowClear: true,
            value: search,
            onChange: (event) => setSearch(event.target.value),
            onSearch: (value) => void load(1, pagination.pageSize, value),
          }}
          actions={(
            <PermissionButton permission="Add"
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => router.push('/alarm/settings/notificationTemplates/new')}
            >
              {t('common.new')}
            </PermissionButton>
          )}
        />
        <div className="min-h-0 flex-1 overflow-hidden">
          <CustomTable
            rowKey="id"
            size="middle"
            loading={loading}
            columns={columns}
            dataSource={items}
            pagination={pagination}
            onChange={(next) => void load(next.current || 1, next.pageSize || 20)}
          />
        </div>
      </div>
      </div>
    </>
  );
}
