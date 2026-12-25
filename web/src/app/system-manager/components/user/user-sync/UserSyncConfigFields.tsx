import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import {
  Alert,
  Button,
  Dropdown,
  Form,
  Input,
  InputNumber,
  Select,
  Spin,
  Switch,
  TreeSelect,
} from 'antd';
import { CloseOutlined, PlusOutlined } from '@ant-design/icons';

import { useUserSyncApi } from '@/app/system-manager/api/user-sync';
import { useChannelApi } from '@/app/system-manager/api/channel';
import useApiClient from '@/utils/request';
import type {
  BusinessTemplate,
  TemplateField,
} from '@/app/system-manager/types/integration-center';
import type { UserSyncDepartmentNode } from '@/app/system-manager/types/user-sync';
import PasswordInitSection from '@/app/system-manager/components/user/user-sync/PasswordInitSection';
import {
  getEffectiveRootDepartmentFieldKey,
  getRootDepartmentInputMode,
  shouldFetchDepartmentOptions,
} from '@/app/system-manager/utils/userSyncUtils';
import {
  ALWAYS_SHOWN_PLATFORM_FIELDS,
  OPTIONAL_PLATFORM_FIELDS,
  PLATFORM_FIELD_META,
  type MappingRow,
  updateMappingRowField,
} from '@/app/system-manager/utils/userSyncPageUtils';

interface UserSyncConfigFieldsProps {
  selectedInstanceId?: number;
  providersLoading: boolean;
  resolvedTemplate: BusinessTemplate | null;
  mappingRows: MappingRow[];
  t: (key: string, fallback?: string) => string;
  onMappingRowsChange: React.Dispatch<React.SetStateAction<MappingRow[]>>;
  mappingError?: string;
  hideRootDepartmentField?: boolean;
  rootScopeField?: string;
  initialRootScopeValue?: string;
}

interface MappingInputRowProps {
  row: MappingRow;
  index: number;
  label: string;
  description?: string;
  placeholder: string;
  required?: boolean;
  invalid?: boolean;
  onChange: (index: number, value: string) => void;
  onRemove?: () => void;
  removeLabel?: string;
}

function toTreeSelectData(nodes: UserSyncDepartmentNode[]): Array<{
  title: string;
  value: string;
  key: string;
  selectable: boolean;
  children?: ReturnType<typeof toTreeSelectData>;
}> {
  return nodes.map((node) => ({
    title: node.name,
    value: node.id,
    key: node.id,
    selectable: node.selectable,
    children: node.children.length > 0 ? toTreeSelectData(node.children) : undefined,
  }));
}

const MappingInputRow = memo(({
  row,
  index,
  label,
  description,
  placeholder,
  required = false,
  invalid = false,
  onChange,
  onRemove,
  removeLabel,
}: MappingInputRowProps) => {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_32px_minmax(0,1fr)] items-center gap-x-3">
      <div className="flex h-8 min-w-0 items-center overflow-hidden rounded border border-[var(--color-border)] bg-[var(--color-fill-1)] px-3 text-[13px] text-[var(--color-text-1)]">
        <span className="shrink-0 whitespace-nowrap font-medium">{label}</span>
        {required ? <span className="ml-1 shrink-0 text-[var(--color-error)]">*</span> : null}
        {description ? (
          <span className="ml-2 hidden min-w-0 truncate text-[12px] text-[var(--color-text-3)] sm:inline" title={description}>
            ({description})
          </span>
        ) : null}
        {onRemove ? (
          <button
            type="button"
            className="ml-auto shrink-0 pl-2 text-[12px] leading-none text-[var(--color-text-3)]"
            aria-label={removeLabel}
            onClick={onRemove}
          >
            <CloseOutlined />
          </button>
        ) : null}
      </div>
      <div className="flex items-center justify-center text-[13px] text-[var(--color-text-3)] select-none">
        →
      </div>
      <div>
        <Input
          value={row.externalField}
          onChange={(event) => onChange(index, event.target.value)}
          placeholder={placeholder}
          status={invalid ? 'error' : undefined}
          className="w-full text-[13px]"
        />
      </div>
    </div>
  );
});

MappingInputRow.displayName = 'MappingInputRow';

const UserSyncConfigFields: React.FC<UserSyncConfigFieldsProps> = ({
  selectedInstanceId,
  providersLoading,
  resolvedTemplate,
  mappingRows,
  t,
  onMappingRowsChange,
  mappingError,
  hideRootDepartmentField = false,
  rootScopeField,
  initialRootScopeValue = '',
}) => {
  const form = Form.useFormInstance();
  const { getDepartmentOptions } = useUserSyncApi();
  const { getChannelData } = useChannelApi();
  const [emailChannels, setEmailChannels] = useState<
    { id: number; name: string }[]
  >([]);
  const fetchedRef = useRef(false);
  const { get } = useApiClient();
  const [customFieldOptions, setCustomFieldOptions] = useState<Array<{ key: string; name: string }>>([]);
  const customFieldsFetchedRef = useRef(false);

  // 整个 UserSyncConfigFields 生命周期内仅 fetch 一次邮件 channel 列表。
  // 用 ref 锁住 (而非 deps) 避免 useChannelApi 每次返回新引用触发无限循环。
  useEffect(() => {
    if (fetchedRef.current) return;
    fetchedRef.current = true;
    (async () => {
      try {
        const resp = await getChannelData({});
        const items: any[] = Array.isArray(resp)
          ? resp
          : Array.isArray((resp as any)?.items)
            ? (resp as any).items
            : Array.isArray((resp as any)?.results)
              ? (resp as any).results
              : [];
        const opts = items
          .filter((c: any) => c?.channel_type === 'email')
          .map((c: any) => ({
            id: typeof c.id === 'number' ? c.id : Number(c.id),
            name: c.name ?? t('system.user.userSyncPage.unnamedEmailChannel'),
          }))
          .filter((o) => !Number.isNaN(o.id));
        // 注释：React 18 dev strict mode 会 mount → cleanup → mount,cleanup 中设 cancelled=true 会让 async 跳过 setState.
        // 取消 cleanup 不再设取消标志,直接在 setEmailChannels 后判断 Unmounted.
        // 但更好做法是 setEmailChannels 总是执行,这样重复 mount 时会重置。fetchedRef 已是 ref,无法重置。
        if (typeof window !== 'undefined') {
          setEmailChannels((prev) => (prev.length === 0 ? opts : prev));
        }
      } catch {
        setEmailChannels([]);
      }
    })();
    // 空 cleanup:React 18 dev 双调用由 fetchedRef 锁住
    return undefined;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (customFieldsFetchedRef.current) return;
    customFieldsFetchedRef.current = true;
    get('/system_mgmt/user_field/search/?enabled_only=1')
      .then((rows: Array<{ key: string; name: string; is_enabled: boolean }>) => {
        setCustomFieldOptions((Array.isArray(rows) ? rows : []).filter((item) => item.is_enabled));
      })
      .catch(() => setCustomFieldOptions([]));
  }, [get]);
  const externalFieldPlaceholder = t('system.user.userSyncPage.externalFieldPlaceholder');
  const watchedDepartmentIdType = Form.useWatch(['business_config', 'department_id_type'], form);
  const departmentIdType = typeof watchedDepartmentIdType === 'string' ? watchedDepartmentIdType : '';
  const [departmentNodes, setDepartmentNodes] = useState<UserSyncDepartmentNode[]>([]);
  const [departmentSelectionMissing, setDepartmentSelectionMissing] = useState(false);
  const [departmentLoadError, setDepartmentLoadError] = useState('');
  const [departmentLoading, setDepartmentLoading] = useState(false);

  const departmentTreeData = useMemo(() => toTreeSelectData(departmentNodes), [departmentNodes]);
  const rootDepartmentFieldKey = useMemo(
    () => getEffectiveRootDepartmentFieldKey({ root_scope_field: rootScopeField }, resolvedTemplate),
    [resolvedTemplate, rootScopeField],
  );
  const inputMode = useMemo(() => getRootDepartmentInputMode(resolvedTemplate), [resolvedTemplate]);
  const watchedRootDepartmentValue = Form.useWatch(['business_config', rootDepartmentFieldKey], form);
  const currentRootDepartmentId = typeof watchedRootDepartmentValue === 'string' ? watchedRootDepartmentValue : '';
  const currentRootDepartmentIdRef = useRef(currentRootDepartmentId);

  useEffect(() => {
    currentRootDepartmentIdRef.current = currentRootDepartmentId;
  }, [currentRootDepartmentId]);

  const handleMappingRowChange = useCallback((index: number, value: string) => {
    onMappingRowsChange((prevRows) => updateMappingRowField(prevRows, index, value));
  }, [onMappingRowsChange]);

  useCurrentEffect(({ isCurrent }) => {

    // antd 5 依赖的 rc-field-form 2.7 里，setFieldValue/setFields 会走 isEqual；
    // Field 的 errors/warnings 共享 EMPTY_ERRORS 引用，被误判为 circular references。
    // setFieldsValue 不走这条路径。校验错误用 Form.Item rules + Alert，不要 setFields({ errors })。
    const writeRootDepartmentValue = (value: string | undefined) => {
      const currentBusinessConfig = (form.getFieldValue('business_config') || {}) as Record<string, unknown>;
      const currentFormValue = String(currentBusinessConfig[rootDepartmentFieldKey] || '');
      const nextFormValue = String(value || '');
      if (nextFormValue === currentFormValue) {
        return;
      }
      form.setFieldsValue({
        business_config: {
          ...currentBusinessConfig,
          [rootDepartmentFieldKey]: value,
        },
      });
    };

    async function fetchDepartmentOptions() {
      if (!selectedInstanceId) {
        setDepartmentNodes([]);
        setDepartmentSelectionMissing(false);
        setDepartmentLoadError('');
        writeRootDepartmentValue(undefined);
        return;
      }

      if (!shouldFetchDepartmentOptions({ selectedInstanceId, template: resolvedTemplate, departmentIdType })) {
        setDepartmentNodes([]);
        setDepartmentSelectionMissing(false);
        setDepartmentLoadError('');
        setDepartmentLoading(false);
        return;
      }

      setDepartmentLoading(true);
      setDepartmentLoadError('');
      try {
        const result = await getDepartmentOptions({
          integration_instance: selectedInstanceId,
          current_root_department_id: currentRootDepartmentIdRef.current || initialRootScopeValue,
          ...(departmentIdType ? { department_id_type: departmentIdType } : {}),
        });
        if (!isCurrent()) return;

        setDepartmentNodes(result.items || []);
        setDepartmentSelectionMissing(result.selection_missing);
        writeRootDepartmentValue(result.selection_missing ? undefined : (result.selected_id || undefined));
      } catch {
        if (!isCurrent()) return;
        setDepartmentNodes([]);
        setDepartmentSelectionMissing(false);
        setDepartmentLoadError(t('system.user.userSyncPage.departmentOptionsLoadFailed'));
      } finally {
        if (isCurrent()) {
          setDepartmentLoading(false);
        }
      }
    }

    fetchDepartmentOptions();
  }, [departmentIdType, form, initialRootScopeValue, resolvedTemplate, rootDepartmentFieldKey, selectedInstanceId, t]);

  const renderManifestField = (field: TemplateField) => {
    if (hideRootDepartmentField && (field.key === rootDepartmentFieldKey || field.key === 'department_id_type')) {
      return null;
    }

    const namePath = ['business_config', field.key];
    const rules = field.required
      ? [{ required: true, whitespace: field.field_type === 'string' || field.field_type === 'textarea' }]
      : undefined;
    const placeholder = field.write_only
      ? t('system.integrationCenter.keepSecretPlaceholder')
      : field.placeholder || undefined;
    const wrapperClassName = field.field_type === 'textarea' ? 'md:col-span-2' : '';
    const isPullDnsListField = field.key === 'root_dns' || field.key === 'root_dn';

    if (field.key === rootDepartmentFieldKey) {
      if (inputMode === 'manual_input') {
        const isTextArea = field.field_type === 'textarea';
        return (
          <div key={field.key} className={isTextArea ? 'md:col-span-2' : wrapperClassName}>
            <Form.Item
              name={namePath}
              label={field.label}
              required={field.required}
              rules={rules}
              extra={isPullDnsListField && field.help_text ? field.help_text : undefined}
              tooltip={!isPullDnsListField && field.help_text ? field.help_text : undefined}
            >
              {isTextArea ? (
                <Input.TextArea
                  placeholder={placeholder}
                  autoSize={isPullDnsListField ? { minRows: 2, maxRows: 8 } : { minRows: 3, maxRows: 8 }}
                  // 长 DN 横向滚动，避免视觉折行被误当成「多行 / 多个 DN」
                  wrap={isPullDnsListField ? 'off' : undefined}
                  className={
                    isPullDnsListField
                      ? 'font-mono text-[13px] leading-6 whitespace-nowrap overflow-x-auto'
                      : undefined
                  }
                />
              ) : (
                <Input placeholder={placeholder} />
              )}
            </Form.Item>
          </div>
        );
      }

      return (
        <div key={field.key} className={wrapperClassName}>
          {departmentSelectionMissing ? (
            <Alert
              className="mb-4"
              message={t('system.user.userSyncPage.departmentSelectionInvalid')}
              type="warning"
              showIcon
            />
          ) : null}
          {departmentLoadError ? (
            <Alert
              className="mb-4"
              message={departmentLoadError}
              type="error"
              showIcon
            />
          ) : null}
          <Form.Item
            name={namePath}
            label={field.label}
            required={field.required}
            rules={[
              { required: field.required },
              {
                validator: async () => {
                  if (departmentLoadError) {
                    throw new Error(departmentLoadError);
                  }
                  if (departmentSelectionMissing) {
                    throw new Error(t('system.user.userSyncPage.departmentSelectionInvalid'));
                  }
                },
              },
            ]}
          >
            <TreeSelect
              treeData={departmentTreeData}
              treeDefaultExpandAll
              loading={departmentLoading}
              disabled={!selectedInstanceId || !!departmentLoadError}
              placeholder={departmentLoading
                ? t('system.user.userSyncPage.departmentOptionsLoading')
                : t('system.user.userSyncPage.rootDepartmentPlaceholder')}
              onChange={() => {
                setDepartmentSelectionMissing(false);
              }}
            />
          </Form.Item>
        </div>
      );
    }

    switch (field.field_type) {
      case 'textarea':
        return (
          <div key={field.key} className={wrapperClassName}>
            <Form.Item
              name={namePath}
              label={field.label}
              required={field.required}
              rules={rules}
              tooltip={field.help_text || undefined}
            >
              <Input.TextArea
                autoSize={{ minRows: 3, maxRows: 8 }}
                placeholder={placeholder}
              />
            </Form.Item>
          </div>
        );
      case 'password':
        return (
          <div key={field.key} className={wrapperClassName}>
            <Form.Item
              name={namePath}
              label={field.label}
              required={field.required}
              rules={rules}
              tooltip={field.help_text || undefined}
            >
              <Input.Password placeholder={placeholder} />
            </Form.Item>
          </div>
        );
      case 'number':
        return (
          <div key={field.key} className={wrapperClassName}>
            <Form.Item
              name={namePath}
              label={field.label}
              required={field.required}
              rules={rules}
              tooltip={field.help_text || undefined}
            >
              <InputNumber className="w-full" placeholder={placeholder} />
            </Form.Item>
          </div>
        );
      case 'boolean':
        return (
          <div key={field.key} className={wrapperClassName}>
            <Form.Item
              name={namePath}
              label={field.label}
              required={field.required}
              tooltip={field.help_text || undefined}
              valuePropName="checked"
            >
              <Switch />
            </Form.Item>
          </div>
        );
      case 'select':
        return (
          <div key={field.key} className={wrapperClassName}>
            <Form.Item
              name={namePath}
              label={field.label}
              required={field.required}
              rules={rules}
              tooltip={field.help_text || undefined}
            >
              <Select
                options={field.options.map((opt) => ({
                  value: opt.value as string | number | boolean,
                  label: String(opt.label),
                }))}
                placeholder={placeholder}
              />
            </Form.Item>
          </div>
        );
      default:
        return (
          <div key={field.key} className={wrapperClassName}>
            <Form.Item
              name={namePath}
              label={field.label}
              required={field.required}
              rules={rules}
              tooltip={field.help_text || undefined}
            >
              <Input placeholder={placeholder} />
            </Form.Item>
          </div>
        );
    }
  };

  return (
    <>
      <div className="mb-2 font-semibold">{t('system.user.userSyncPage.accessConfig')}</div>
      <div className="mb-5 text-[13px] text-[var(--color-text-3)]">
        {t('system.user.userSyncPage.accessHint')}
      </div>
      {selectedInstanceId ? (
        providersLoading ? (
          <div className="flex items-center justify-center py-4">
            <Spin spinning size="small" />
          </div>
        ) : resolvedTemplate ? (
          resolvedTemplate.groups.map((group) => {
            if (group.fields.length === 0) return null;
            return (
              <div key={group.key} className="mb-2">
                {group.title ? (
                  <div className="mb-3 mt-1 text-[14px] font-medium text-[var(--color-text-2)]">{group.title}</div>
                ) : null}
                <div className="grid grid-cols-1 gap-x-4 md:grid-cols-2">
                  {group.fields.map((field) => renderManifestField(field))}
                </div>
              </div>
            );
          })
        ) : (
          <Alert
            type="warning"
            showIcon
            className="mb-4"
            message={t('system.user.userSyncPage.manifestNotFound')}
          />
        )
      ) : null}
      {/* 本地密码初始化(每个同步源独立配置;与 manifest 字段并列) */}
      <PasswordInitSection emailChannels={emailChannels ?? []} t={t} />
      <div className="mt-6 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-4">
        <div className="mb-4 font-semibold text-[var(--color-text-1)]">
          {t('system.user.userSyncPage.fieldMappingTitle')}
        </div>
        <div className="grid grid-cols-[minmax(0,1fr)_32px_minmax(0,1fr)] gap-x-3 text-[13px] font-medium text-[var(--color-text-3)]">
          <div>{t('system.user.userSyncPage.platformFieldColumn')}</div>
          <div />
          <div>{t('system.user.userSyncPage.externalFieldColumn')}</div>
        </div>
        <div className="mt-3 space-y-2.5">
          {mappingRows.map((row, index) => {
            const meta = PLATFORM_FIELD_META[row.platformField as keyof typeof PLATFORM_FIELD_META];
            const customField = customFieldOptions.find((item) => item.key === row.platformField);
            return (
              <MappingInputRow
                key={row.platformField}
                row={row}
                index={index}
                label={meta ? t(meta.labelKey) : (customField?.name || row.platformField)}
                description={meta ? t(meta.descKey) : undefined}
                placeholder={externalFieldPlaceholder}
                required={row.platformField === 'username'}
                invalid={row.platformField === 'username' && Boolean(mappingError)}
                onChange={handleMappingRowChange}
                onRemove={ALWAYS_SHOWN_PLATFORM_FIELDS.includes(row.platformField as typeof ALWAYS_SHOWN_PLATFORM_FIELDS[number])
                  ? undefined
                  : () => onMappingRowsChange((rows) => rows.filter((item) => item.platformField !== row.platformField))}
                removeLabel={t('common.delete')}
              />
            );
          })}
        </div>
        {(() => {
          const taken = new Set(mappingRows.map((row) => row.platformField));
          const addable = [
            ...OPTIONAL_PLATFORM_FIELDS
              .filter((key) => !taken.has(key))
              .map((key) => ({ key, label: t(PLATFORM_FIELD_META[key].labelKey) })),
            ...customFieldOptions
              .filter((item) => !taken.has(item.key))
              .map((item) => ({ key: item.key, label: item.name })),
          ];
          if (addable.length === 0) return null;
          return (
            <div className="mt-3 w-full [&_.ant-dropdown-trigger]:block [&_.ant-dropdown-trigger]:w-full">
              <Dropdown
                trigger={['click']}
                menu={{
                  items: addable,
                  onClick: ({ key }) => {
                    onMappingRowsChange((rows) => {
                      if (rows.some((row) => row.platformField === key)) return rows;
                      return [...rows, { platformField: key, externalField: '' }];
                    });
                  },
                }}
              >
                <Button type="dashed" block htmlType="button" icon={<PlusOutlined />} className="w-full">
                  {t('system.user.userSyncPage.addCustomField')}
                </Button>
              </Dropdown>
            </div>
          );
        })()}
        {resolvedTemplate?.available_external_fields && resolvedTemplate.available_external_fields.length > 0 ? (
          <div className="mt-3.5 flex flex-wrap items-center gap-1.5 rounded-md bg-[var(--color-fill-1)] px-3 py-2 text-[12px] text-[var(--color-text-3)]">
            <span className="font-medium text-[var(--color-text-2)]">
              {t('system.user.userSyncPage.externalFieldsHint')}
            </span>
            <span className="text-[var(--color-text-3)]">
              {resolvedTemplate.available_external_fields.join('、')}
            </span>
          </div>
        ) : null}
      </div>
    </>
  );
};

export default UserSyncConfigFields;
