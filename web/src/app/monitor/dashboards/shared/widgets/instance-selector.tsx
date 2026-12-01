'use client';

import React from 'react';
import { Select } from 'antd';
import {
  describeInstanceHostLine,
  hostDisplayName
} from '../linked-host';
import { useLinkedHostCatalog } from '../use-linked-host';
import { HostIdentityTooltip } from './host-identity-tip';

export interface InstanceSelectorOption {
  label: string;
  value: string;
  searchTokens?: string[];
  nodeId?: string;
  ip?: string;
  port?: string;
  /** 已经解析好的所属主机名。没有则按节点或 IP 到主机目录里找。 */
  hostName?: string;
}

export function InstanceOptionLines({
  label,
  hostName,
  address
}: {
  label: React.ReactNode;
  hostName: string;
  address: string;
}) {
  const hostname = hostDisplayName(hostName);
  return (
    <HostIdentityTooltip hostname={hostname} ip={address} placement="right">
      <span
        className="box-border block w-full whitespace-normal break-words px-3 py-[5px]"
        data-instance-option=""
        data-instance-tip-anchor="row"
        data-instance-lines={hostname ? '2' : '1'}
        data-instance-address={address || undefined}
      >
        <span className="block text-[13px] text-[var(--color-text-1)]">{label}</span>
        {hostname ? (
          <span
            className="block text-[12px] leading-4 text-[var(--color-text-3)]"
            data-instance-host=""
          >
            {hostname}
          </span>
        ) : null}
      </span>
    </HostIdentityTooltip>
  );
}

export interface InstanceSelectorStyles {
  readonly inlineInstanceSelector?: string;
  readonly instanceSelectorLabel?: string;
  readonly instanceSelectorField?: string;
  readonly [key: string]: string | undefined;
}

export interface InstanceSelectorProps {
  value?: string;
  options: readonly InstanceSelectorOption[];
  onChange: (value: string) => void;
  loading?: boolean;
  placeholder?: string;
  title?: string;
  label?: string;
  popupWidth?: number;
  /** 实例选择：最小 320、最大 480，下拉不跟框宽，选项换行，第二行是所属主机名。 */
  wide?: boolean;
  styles: InstanceSelectorStyles;
}

export function InstanceSelector({
  value,
  options,
  onChange,
  loading = false,
  placeholder = '选择实例',
  title,
  label = '实例',
  popupWidth = 360,
  wide = false,
  styles
}: InstanceSelectorProps) {
  const hosts = useLinkedHostCatalog(wide);
  const selected = options.find((item) => item.value === value);
  const selectedLabel = selected?.label || title || '';
  const byValue = new Map(options.map((item) => [item.value, item]));
  const lineOf = (item: InstanceSelectorOption | undefined) => (
    describeInstanceHostLine(item || {}, hosts ?? [])
  );
  return (
    <div className={styles.instanceSelectorField}>
      {label ? <span className={styles.instanceSelectorLabel}>{label}</span> : null}
      <Select
        className={styles.inlineInstanceSelector}
        style={wide ? { width: 360, minWidth: 320, maxWidth: 480 } : undefined}
        value={value}
        loading={loading}
        options={options as { label: string; value: string }[]}
        onChange={onChange}
        placeholder={placeholder}
        title={wide ? selectedLabel : title}
        showSearch
        optionFilterProp="label"
        optionLabelProp="label"
        popupMatchSelectWidth={wide ? false : popupWidth}
        styles={wide ? { popup: { root: { minWidth: 320 } } } : undefined}
        classNames={wide ? {
          popup: {
            root: 'instance-option-tip-dropdown [&_.ant-select-item]:p-0! [&_.ant-select-item-option-content]:overflow-visible! [&_.ant-select-item-option-content]:whitespace-normal!'
          }
        } : undefined}
        optionRender={wide ? (option) => {
          const data = byValue.get(String(option.value ?? '')) || (option.data as InstanceSelectorOption);
          const line = lineOf(data);
          return (
            <InstanceOptionLines
              label={option.label}
              hostName={line.hostName}
              address={line.address}
            />
          );
        } : undefined}
        filterOption={(input, option) => {
          const searchText = input.trim().toLowerCase();
          if (!searchText) return true;
          const data = byValue.get(String(option?.value ?? ''));
          const line = wide ? lineOf(data) : { hostName: '', address: '' };
          const tokens = [
            ...(data?.searchTokens || []),
            line.hostName,
            line.address
          ];
          return tokens.some((token) => token.toLowerCase().includes(searchText));
        }}
        variant="borderless"
      />
    </div>
  );
}
