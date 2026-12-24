'use client';

import { useEffect, useState, type ComponentProps, type ReactNode } from 'react';
import { Button, Input, Popconfirm, Tabs, type TabsProps } from 'antd';
import { EditOutlined, EyeOutlined, ExportOutlined, DeleteOutlined, SettingOutlined, UnorderedListOutlined, PlayCircleOutlined, HistoryOutlined, LinkOutlined, ReloadOutlined, PlusOutlined } from '@ant-design/icons';
import ToolbarSplitShell from '@/components/toolbar-split-shell';
import PermissionWrapper from '@/components/permission';
import MoreActionsDropdown, { type MoreActionsDropdownItem } from '@/components/more-actions-dropdown';
import { useTranslation } from '@/utils/i18n';

const icons = {
  edit: <EditOutlined />, view: <EyeOutlined />, export: <ExportOutlined />,
  delete: <DeleteOutlined />, configure: <SettingOutlined />, data: <UnorderedListOutlined />,
  publish: <PlayCircleOutlined />, history: <HistoryOutlined />, reference: <LinkOutlined />,
  retry: <ReloadOutlined />,
};

export interface ItsmRowAction extends MoreActionsDropdownItem {
  kind?: keyof typeof icons;
  hidden?: boolean;
  /** 调用方标明的低频操作。仅当更多里至少还有一项时才收进菜单。 */
  more?: boolean;
}

function splitRowActions(visible: ItsmRowAction[]) {
  const overflow = visible.filter(item => item.more);
  if (overflow.length < 2) return { direct: visible, overflow: [] as ItsmRowAction[] };
  return { direct: visible.filter(item => !item.more), overflow };
}

function RowActionButton({ item, confirm = false }: { item: ItsmRowAction; confirm?: boolean }) {
  const label = typeof item.label === 'string' ? item.label : item.key;
  return <Button type="link" size="small" danger={item.danger} aria-label={label} disabled={item.disabled} className="!h-auto !px-0"
    onClick={event => { event.stopPropagation(); if (!confirm) item.onClick?.(event); }}>{item.label}</Button>;
}

function RowAction({ item }: { item: ItsmRowAction }) {
  const button = item.confirm
    ? <Popconfirm title={item.confirm.title} description={item.confirm.content} okText={item.confirm.okText} cancelText={item.confirm.cancelText}
      disabled={item.disabled} onConfirm={() => item.onClick?.()}>
      <RowActionButton item={item} confirm />
    </Popconfirm>
    : <RowActionButton item={item} />;
  if (!item.permission) return button;
  const required = Array.isArray(item.permission) ? item.permission : [item.permission];
  return <PermissionWrapper requiredPermissions={required}>{button}</PermissionWrapper>;
}

/** 调用方保留权限、节点条件及业务回调；这里只统一呈现。两个及以下用文字并排，更多只在至少收进两项时出现。 */
export function ItsmRowActions({ items }: { items: ItsmRowAction[] }) {
  const { t } = useTranslation();
  const visible = items.filter(item => !item.hidden);
  const { direct, overflow } = splitRowActions(visible);
  if (!visible.length) return null;
  return <span className="inline-flex items-center gap-3 whitespace-nowrap">
    {direct.map(item => <RowAction key={item.key} item={item} />)}
    {overflow.length > 0 && <MoreActionsDropdown ariaLabel={t('itsm.common.moreActions')} stopPropagation items={overflow.map(item => ({ ...item, icon: item.icon || (item.kind ? icons[item.kind] : undefined) }))} />}
  </span>;
}

function ItsmListSearch({ search }: {
  search: { value: string; onChange: (value: string) => void; placeholder?: string; label?: string };
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState(search.value);
  useEffect(() => { setDraft(search.value); }, [search.value]);
  return <Input.Search className="w-60 max-w-full" aria-label={search.label || search.placeholder || t('itsm.common.search')}
    placeholder={search.placeholder || t('itsm.common.searchNameOrKey')} allowClear value={draft}
    onChange={event => {
      const next = event.target.value;
      setDraft(next);
      if (!next) search.onChange('');
    }}
    onSearch={value => {
      const next = value.trim();
      setDraft(next);
      search.onChange(next);
    }} />;
}

export function ItsmListToolbar({ leading, filters, search, actions }: {
  leading?: ReactNode;
  filters?: ReactNode;
  search?: { value: string; onChange: (value: string) => void; placeholder?: string; label?: string };
  actions?: ReactNode;
}) {
  // DESIGN.md：左侧仅视图分组，筛选、搜索和公共操作成组靠右。
  // 搜索与系统列表一致：回车或点击搜索图标才生效，清空输入立即恢复。
  return <ToolbarSplitShell className="shrink-0" leading={leading} leadingClassName="max-w-full"
    trailingClassName="min-w-0 max-w-full" trailing={<>
    {filters}
    {search && <ItsmListSearch search={search} />}
    {actions}
  </>} />;
}

/** 与列表工具栏同行的无背景分组，沿用 AntD 键盘及溢出行为。 */
export function ItsmListTabs(props: Pick<TabsProps, 'activeKey' | 'onChange' | 'items'>) {
  return <Tabs {...props} type="line" className="min-w-0 max-w-full [&>.ant-tabs-nav]:!mb-0 [&>.ant-tabs-nav]:!bg-transparent [&_.ant-tabs-tab]:!bg-transparent" />;
}

export function ItsmCreateButton(props: Omit<ComponentProps<typeof Button>, 'icon' | 'type'>) {
  const { t } = useTranslation();
  return <Button aria-label={typeof props.children === 'string' ? props.children : t('itsm.common.create')} {...props} type="primary" icon={<PlusOutlined />}>{props.children || t('itsm.common.create')}</Button>;
}
