import React, { useEffect, useRef, useState } from 'react';
import { Button, Drawer, Dropdown, Modal, Space } from 'antd';
import { DownOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import useUnsavedConfirm from '@/hooks/useUnsavedConfirm';
import { useSubscriptionList, useSubscriptionMutation } from '@/app/cmdb/hooks/useSubscription';
import SubscriptionRuleList from './subscriptionRuleList';
import SubscriptionRuleForm, { type SubscriptionRuleFormRef } from './subscriptionRuleForm';
import SearchActionBar from '@/components/search-action-bar';
import type { QuickSubscribeDefaults, SubscriptionRule } from '@/app/cmdb/types/subscription';

interface SubscriptionDrawerProps {
  open: boolean;
  onClose: () => void;
  modelId: string;
  modelName: string;
  quickDefaults?: QuickSubscribeDefaults;
  quickCreateToken?: number;
  canCreateFromSelection?: boolean;
  canCreateFromFilter?: boolean;
  onCreateFromSelection?: () => void;
  onCreateFromFilter?: () => void;
  onCreateBlank?: () => void;
}

const SubscriptionDrawer: React.FC<SubscriptionDrawerProps> = ({
  open,
  onClose,
  modelId,
  modelName,
  quickDefaults,
  quickCreateToken = 0,
  canCreateFromSelection = false,
  canCreateFromFilter = false,
  onCreateFromSelection,
  onCreateFromFilter,
  onCreateBlank,
}) => {
  const { t } = useTranslation();
  const guardClose = useUnsavedConfirm();
  const { rules, loading, pagination, fetchRules, refresh } = useSubscriptionList();
  const { submitting, createRule, updateRule, deleteRule, toggleRule } = useSubscriptionMutation();
  const [search, setSearch] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');
  const [editingRule, setEditingRule] = useState<SubscriptionRule | undefined>();
  const [formOpen, setFormOpen] = useState(false);
  const formRef = useRef<SubscriptionRuleFormRef>(null);

  useEffect(() => {
    if (open) {
      fetchRules({ page: 1, page_size: 10, name: '' });
      setSearch('');
      setAppliedSearch('');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) {
      setFormOpen(false);
      setEditingRule(undefined);
      return;
    }

    if (quickDefaults?.source && quickDefaults.source !== 'drawer') {
      setEditingRule(undefined);
      setFormOpen(true);
    }
  }, [open, quickDefaults?.source, quickCreateToken]);

  const handleSearch = (value: string) => {
    setSearch(value);
    setAppliedSearch(value);
    fetchRules({ page: 1, page_size: pagination.pageSize, name: value });
  };

  const onSubmit = async (payload: any, enabled: boolean) => {
    if (editingRule) {
      await updateRule(editingRule.id, payload);
    } else {
      await createRule({ ...payload, is_enabled: enabled });
    }
    setFormOpen(false);
    setEditingRule(undefined);
    await refresh();
  };

  const closeRuleForm = () => {
    setFormOpen(false);
    setEditingRule(undefined);
  };

  const handleRuleFormCancel = () =>
    guardClose(!!formRef.current?.isDirty(), closeRuleForm);

  return (
    <Drawer
      open={open}
      width={830}
      maskClosable={false}
      onClose={() => {
        setFormOpen(false);
        setEditingRule(undefined);
        onClose();
      }}
      title={t('subscription.ruleManagement')}
      destroyOnHidden
      styles={{
        body: {
          display: 'flex',
          flexDirection: 'column',
          minHeight: 0,
          overflow: 'hidden',
        },
      }}
    >
      <SearchActionBar
        layout="split"
        className="shrink-0"
        searchClassName="!w-60"
        searchProps={{
          placeholder: t('subscription.searchRules'),
          allowClear: true,
          value: search,
          onChange: (e) => setSearch(e.target.value),
          onSearch: handleSearch,
        }}
        actions={(
          <Space>
            {onCreateFromSelection && onCreateFromFilter ? (
              <Dropdown
                menu={{
                  items: [
                    {
                      key: 'selection',
                      label: t('subscription.createFromSelection'),
                      disabled: !canCreateFromSelection,
                      onClick: () => onCreateFromSelection(),
                    },
                    {
                      key: 'filter',
                      label: t('subscription.createFromFilter'),
                      disabled: !canCreateFromFilter,
                      onClick: () => onCreateFromFilter(),
                    },
                  ],
                }}
              >
                <Button>
                  <Space>
                    {t('subscription.createFromCurrent')}
                    <DownOutlined />
                  </Space>
                </Button>
              </Dropdown>
            ) : null}
            <Button
              type="primary"
              onClick={() => {
                onCreateBlank?.();
                setEditingRule(undefined);
                setFormOpen(true);
              }}
            >
              {t('subscription.createRule')}
            </Button>
          </Space>
        )}
      />

      <div className="relative min-h-0 flex-1">
        <SubscriptionRuleList
          rules={rules}
          loading={loading}
          pagination={pagination}
          onPageChange={(page, pageSize) => fetchRules({ page, page_size: pageSize, name: appliedSearch })}
          onEdit={(rule) => {
            setEditingRule(rule);
            setFormOpen(true);
          }}
          onDelete={async (id) => {
            await deleteRule(id);
            await refresh();
          }}
          onToggle={async (id) => {
            await toggleRule(id);
            await refresh();
          }}
        />
      </div>

      <Modal
        open={formOpen}
        width="min(880px, calc(100vw - 48px))"
        title={editingRule ? t('subscription.editRule') : t('subscription.createRule')}
        centered
        maskClosable={false}
        onCancel={handleRuleFormCancel}
        footer={(
          <Space wrap style={{ width: '100%', justifyContent: 'flex-end' }}>
            <Button
              type="primary"
              loading={submitting}
              onClick={() => void formRef.current?.submit(true)}
            >
              {t('subscription.saveAndEnable')}
            </Button>
            <Button
              loading={submitting}
              onClick={() => void formRef.current?.submit(false)}
            >
              {t('subscription.saveOnly')}
            </Button>
            <Button onClick={handleRuleFormCancel}>
              {t('subscription.cancel')}
            </Button>
          </Space>
        )}
        destroyOnHidden
        styles={{
          body: {
            maxHeight: 'calc(100vh - 220px)',
            overflowY: 'auto',
            paddingTop: 24,
            paddingLeft: 24,
            paddingRight: 24,
          },
        }}
      >
        <SubscriptionRuleForm
          key={editingRule?.id ?? `${quickDefaults?.source || 'drawer'}-${quickCreateToken}`}
          ref={formRef}
          initialValues={editingRule}
          quickDefaults={quickDefaults}
          modelId={modelId}
          modelName={modelName}
          onSubmitAndEnable={(data) => onSubmit(data, true)}
          onSubmitOnly={(data) => onSubmit(data, false)}
        />
      </Modal>
    </Drawer>
  );
};

export default SubscriptionDrawer;
