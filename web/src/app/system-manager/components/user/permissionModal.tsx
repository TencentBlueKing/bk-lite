import React, { useEffect, useMemo, useState } from 'react';
import { flushSync } from 'react-dom';
import { Button, Form, Input, Select } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useClientData } from '@/context/client';
import OperateModal from '@/components/operate-modal';
import CustomTable from '@/components/custom-table';
import { useRoleApi } from '@/app/system-manager/api/application';
import {
  AppPermission,
  GroupDataRuleOption,
  PermissionModalProps,
  PermissionFormValues,
} from '@/app/system-manager/types/permission';

const PermissionModal: React.FC<PermissionModalProps> = ({
  visible,
  rules = {},
  node,
  onOk,
  onCancel,
  onCreate,
  clientModules: injectedClientModules,
  fetchGroupDataRule: injectedFetchGroupDataRule,
}) => {
  const { t } = useTranslation();
  const [form] = Form.useForm<PermissionFormValues>();
  const { clientData } = useClientData();
  const { getGroupDataRule } = useRoleApi();

  const [appDataPermissions, setAppDataPermissions] = useState<{ [key: string]: GroupDataRuleOption[] }>({});
  const [appData, setAppData] = useState<AppPermission[]>([]);
  const [appLoadingStates, setAppLoadingStates] = useState<{ [key: string]: boolean }>({});
  const [openApp, setOpenApp] = useState<string | null>(null);

  const clientModules = useMemo(
    () => injectedClientModules
      ?? clientData.filter(client => client.name !== 'ops-console').map(client => client.name),
    [clientData, injectedClientModules]
  );
  const fetchGroupDataRule = injectedFetchGroupDataRule ?? getGroupDataRule;

  useEffect(() => {
    if (visible && node) {
      fetchAllAppDataRules();
      form.setFieldsValue({
        groupName: typeof node?.title === 'string' ? node.title : ''
      });

      const newAppData = clientModules.map((item, index) => {
        let permission = 0;
        const ruleValue = rules[item];
        
        if (Array.isArray(ruleValue)) {
          permission = ruleValue.find(val => val !== 0) || 0;
        } else if (typeof ruleValue === 'number') {
          permission = ruleValue;
        } else {
          permission = 0;
        }
        
        
        return {
          key: index.toString(),
          app: item,
          permission: permission,
        };
      });
      
      setAppData(newAppData);
    }
  }, [visible, node, rules, form, clientModules]);

  const fetchAllAppDataRules = async () => {
    if (!node?.key) return;

    const initialLoadingStates = clientModules.reduce((acc, app) => {
      acc[app] = true;
      return acc;
    }, {} as { [key: string]: boolean });
    setAppLoadingStates(initialLoadingStates);

    try {
      const allData = await fetchGroupDataRule({
        params: { 
          group_id: node.key.toString()
        }
      });

      const groupedPermissions: { [key: string]: GroupDataRuleOption[] } = {};
      
      clientModules.forEach(app => {
        groupedPermissions[app] = [];
      });

      if (allData && Array.isArray(allData)) {
        allData.forEach((permission: GroupDataRuleOption) => {
          if (permission.app && groupedPermissions[permission.app]) {
            groupedPermissions[permission.app].push(permission);
          }
        });
      }

      setAppDataPermissions(groupedPermissions);
    } catch (error) {
      console.error('Failed to fetch group data rules:', error);
      const emptyPermissions = clientModules.reduce((acc, app) => {
        acc[app] = [];
        return acc;
      }, {} as { [key: string]: GroupDataRuleOption[] });
      setAppDataPermissions(emptyPermissions);
    } finally {
      const clearedLoadingStates = clientModules.reduce((acc, app) => {
        acc[app] = false;
        return acc;
      }, {} as { [key: string]: boolean });
      setAppLoadingStates(clearedLoadingStates);
    }
  };

  const columns = [
    {
      title: t('system.permission.app'),
      dataIndex: 'app',
      key: 'app',
      width: 150,
    },
    {
      title: t('system.permission.dataPermission'),
      dataIndex: 'permission',
      key: 'permission',
      render: (_text: unknown, record: AppPermission, index: number) => {
        const options = [
          { value: 0, label: t('system.permission.fullPermission') }
        ];
        
        const currentAppPermissions = appDataPermissions[record.app] || [];
        if (currentAppPermissions.length > 0) {
          currentAppPermissions.forEach(permission => {
            options.push({ value: Number(permission.id), label: permission.name });
          });
        }

        const isAppLoading = appLoadingStates[record.app] || false;
        
        const currentPermission = appData[index]?.permission ?? 0;
        

        return (
          <Select
            key={`${record.app}-${currentPermission}`}
            value={currentPermission}
            className="w-full"
            options={options}
            loading={isAppLoading}
            disabled={isAppLoading}
            placeholder={t('common.select')}
            open={openApp === record.app}
            onOpenChange={(open) => setOpenApp(open ? record.app : null)}
            onChange={(value: number) => {
              setAppData(prevData => {
                const newData = [...prevData];
                if (newData[index]) {
                  newData[index] = { ...newData[index], permission: value };
                }
                return newData;
              });
              setOpenApp(null);
            }}
            popupRender={onCreate ? (menu) => (
              <div>
                {menu}
                <div className="border-t border-[var(--color-border)] px-2 py-1">
                  <Button
                    type="link"
                    size="small"
                    icon={<PlusOutlined />}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => {
                      flushSync(() => setOpenApp(null));
                      onCreate(record.app);
                    }}
                  >
                    {t('system.user.form.create')}
                  </Button>
                </div>
              </div>
            ) : undefined}
          />
        );
      },
    },
  ];

  const isAnyAppLoading = Object.values(appLoadingStates).some(loading => loading);

  const handleOk = () => {
    form.validateFields().then((values: PermissionFormValues) => {
      onOk({ ...values, permissions: appData });
    });
  };

  const handleCancel = () => {
    form.resetFields();
    setAppData([]);
    setAppDataPermissions({});
    setAppLoadingStates({});
    setOpenApp(null);
    onCancel();
  };

  return (
    <OperateModal
      title={t('system.permission.setDataPermission')}
      open={visible}
      onOk={handleOk}
      onCancel={handleCancel}
      destroyOnClose
      confirmLoading={isAnyAppLoading}
      width={550}
      styles={{ body: { overflowY: 'auto', maxHeight: 'calc(55vh - 48px)' } }}
      footer={onCreate ? (
        <div className="flex items-center justify-between">
          <button
            type="button"
            className="flex cursor-pointer items-center gap-1 border-0 bg-transparent p-0 text-[13px] leading-5 text-[var(--color-primary)]"
            onClick={() => onCreate()}
          >
            <svg viewBox="0 0 12 12" className="h-3 w-3 shrink-0" aria-hidden>
              <path d="M6 1.25v9.5M1.25 6h9.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
            </svg>
            {t('system.user.form.createRule')}
          </button>
          <div className="flex items-center gap-2">
            <Button onClick={handleCancel}>{t('common.cancel')}</Button>
            <Button type="primary" loading={isAnyAppLoading} onClick={handleOk}>{t('common.confirm')}</Button>
          </div>
        </div>
      ) : undefined}
    >
      <Form
        form={form}
        layout="vertical"
      >
        <Form.Item
          name="groupName"
          label={t('common.organization')}
          rules={[{ required: true, message: t('system.permission.pleaseInputGroupName') }]}
        >
          <Input disabled />
        </Form.Item>
        <Form.Item label={t('system.permission.dataPermission')}>
          <CustomTable
            columns={columns}
            dataSource={appData}
            pagination={false}
            size="small"
            rowKey="key"
            bordered={false}
            loading={isAnyAppLoading}
          />
        </Form.Item>
      </Form>
    </OperateModal>
  );
};

export default PermissionModal;
