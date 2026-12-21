import React, { useEffect, useRef, useState } from 'react';
import dayjs from 'dayjs';
import { Button, Popconfirm, Space, Switch, Table, Tooltip } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useUserInfoContext } from '@/context/userInfo';
import { getOrganizationDisplayText } from '@/app/cmdb/utils/common';
import type { SubscriptionRule } from '@/app/cmdb/types/subscription';

interface SubscriptionRuleListProps {
  rules: SubscriptionRule[];
  loading: boolean;
  pagination: { current: number; pageSize: number; total: number };
  onPageChange: (page: number, pageSize: number) => void;
  onEdit: (rule: SubscriptionRule) => void;
  onDelete: (id: number) => void;
  onToggle: (id: number) => void;
}

const SubscriptionRuleList: React.FC<SubscriptionRuleListProps> = ({
  rules,
  loading,
  pagination,
  onPageChange,
  onEdit,
  onDelete,
  onToggle,
}) => {
  const { t } = useTranslation();
  const { flatGroups } = useUserInfoContext();
  const shellRef = useRef<HTMLDivElement>(null);
  const [bodyHeight, setBodyHeight] = useState<number>();

  // scroll.y 只限制最大高度，行数少时表体会缩回去。按抽屉剩余高度把表体定住。
  useEffect(() => {
    const shell = shellRef.current;
    if (!shell) return;

    const measure = () => {
      const header = shell.querySelector<HTMLElement>('.ant-table-header, .ant-table-thead');
      const pager = shell.querySelector<HTMLElement>('.ant-table-pagination');
      const headerHeight = header?.getBoundingClientRect().height ?? 0;
      const pagerHeight = pager?.getBoundingClientRect().height ?? 0;
      const pagerStyle = pager ? window.getComputedStyle(pager) : null;
      const pagerMargin = pagerStyle
        ? (Number.parseFloat(pagerStyle.marginTop) || 0) + (Number.parseFloat(pagerStyle.marginBottom) || 0)
        : 0;
      const next = Math.floor(shell.clientHeight - headerHeight - pagerHeight - pagerMargin);
      if (!Number.isFinite(next) || next <= 0) return;
      setBodyHeight((previous) => {
        if (previous !== undefined && Math.abs(previous - next) <= 1) return previous;
        return next;
      });
    };

    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(shell);
    return () => observer.disconnect();
  }, [loading, rules.length, pagination.current, pagination.pageSize, pagination.total, bodyHeight]);

  return (
    <div
      ref={shellRef}
      className="subscription-rule-list absolute inset-0 overflow-hidden"
      style={{ '--subscription-rule-body': `${bodyHeight ?? 0}px` } as React.CSSProperties}
    >
      <style>{`
        .subscription-rule-list .ant-table-body {
          min-height: var(--subscription-rule-body);
          overflow-y: auto !important;
        }
      `}</style>
      <Table<SubscriptionRule>
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={rules}
        scroll={bodyHeight ? { y: bodyHeight } : undefined}
        pagination={{
          current: pagination.current,
          pageSize: pagination.pageSize,
          total: pagination.total,
          showSizeChanger: true,
          showTotal: (total) => `共 ${total} 条`,
          pageSizeOptions: [10, 20, 50, 100],
          onChange: onPageChange,
        }}
        columns={[
          {
            title: t('subscription.ruleName'),
            dataIndex: 'name',
            key: 'name',
            ellipsis: true,
            render: (_, record) => (
              <Tooltip title={record.name}>
                <Button
                  type="link"
                  style={{ paddingInline: 0, maxWidth: '100%' }}
                  onClick={() => onEdit(record)}
                >
                  <span className="truncate block">{record.name}</span>
                </Button>
              </Tooltip>
            ),
          },
          {
            title: t('subscription.organization'),
            dataIndex: 'organization',
            key: 'organization',
            width: 100,
            ellipsis: true,
            render: (value) => {
              const text = getOrganizationDisplayText(value, flatGroups);
              return (
                <Tooltip title={text}>
                  <span>{text}</span>
                </Tooltip>
              );
            },
          },
          {
            title: t('subscription.targetModel'),
            dataIndex: 'model_id',
            key: 'model_id',
            width: 110,
            ellipsis: true,
          },
          {
            title: t('subscription.status'),
            dataIndex: 'is_enabled',
            key: 'is_enabled',
            width: 70,
            render: (_, record) => (
              <Tooltip
                title={
                  record.is_enabled
                    ? t('subscription.enabled')
                    : t('subscription.disabled')
                }
              >
                <Switch
                  size="small"
                  checked={record.is_enabled}
                  disabled={!record.can_manage}
                  onChange={() => onToggle(record.id)}
                />
              </Tooltip>
            ),
          },
          {
            title: t('subscription.lastTriggeredAt'),
            dataIndex: 'last_triggered_at',
            key: 'last_triggered_at',
            width: 160,
            render: (v) => (v ? dayjs(v).format('YYYY-MM-DD HH:mm:ss') : '-'),
          },
          {
            title: t('common.actions'),
            key: 'actions',
            width: 110,
            render: (_, record) => {
              const editBtn = (
                <Button
                  type="link"
                  size="small"
                  style={{ padding: 0 }}
                  disabled={!record.can_manage}
                  onClick={() => onEdit(record)}
                >
                  {t('common.edit')}
                </Button>
              );
              const deleteBtn = (
                <Popconfirm
                  title={t('subscription.deleteConfirm')}
                  onConfirm={() => onDelete(record.id)}
                  disabled={!record.can_manage}
                >
                  <Button
                    type="link"
                    size="small"
                    danger
                    style={{ padding: 0 }}
                    disabled={!record.can_manage}
                  >
                    {t('common.delete')}
                  </Button>
                </Popconfirm>
              );
              if (!record.can_manage) {
                return (
                  <Space size={12}>
                    <Tooltip title={t('subscription.onlyOwnerCanManage')}>
                      {editBtn}
                    </Tooltip>
                    <Tooltip title={t('subscription.onlyOwnerCanManage')}>
                      {deleteBtn}
                    </Tooltip>
                  </Space>
                );
              }
              return (
                <Space size={12}>
                  {editBtn}
                  {deleteBtn}
                </Space>
              );
            },
          },
        ]}
      />
    </div>
  );
};

export default SubscriptionRuleList;
