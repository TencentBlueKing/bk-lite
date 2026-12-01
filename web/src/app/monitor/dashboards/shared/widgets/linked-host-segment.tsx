'use client';

import React from 'react';
import Link from 'next/link';
import { useDashboardText } from '../utils/content-i18n';
import {
  hostDisplayName,
  LINKED_HOST_LABEL,
  LINKED_HOST_LABEL_ID,
  LINKED_HOST_UNLINKED,
  LINKED_HOST_UNLINKED_ID,
  linkedHostHoverIp,
  type LinkedHostCandidate
} from '../linked-host';
import { HostIdentityTooltip } from './host-identity-tip';

/**
 * 专业盘实例名下的所属主机槽。
 * 有唯一主机关联时，「所属主机」后接可点的主机名。
 * 对不上时仍留下「无所属主机」，不是链接。
 */
export function LinkedHostSegment({
  host,
  href,
  pending,
  address = ''
}: {
  host: LinkedHostCandidate | null;
  href: string;
  pending: boolean;
  /** 实例地址。所属主机没有 IP 时，悬停仍给出这一份，没有则不编造。 */
  address?: string;
}) {
  const { t } = useDashboardText();
  const hostname = host ? hostDisplayName(host.name) : '';
  const ip = linkedHostHoverIp(host, address);
  const withTip = (node: React.ReactElement) => (
    <HostIdentityTooltip hostname={hostname} ip={ip} placement="top">
      {node}
    </HostIdentityTooltip>
  );
  if (pending) {
    return (
      <span
        className="inline-block h-3 w-[88px] shrink-0 animate-neutral-pulse rounded bg-[var(--color-fill-2)]"
        data-linked-host="pending"
        aria-hidden="true"
      />
    );
  }
  if (host && href && hostname) {
    return withTip(
      <span
        className="inline-flex min-w-0 items-center overflow-hidden"
        data-linked-host="linked"
        data-mysql-identity-host="linked"
        data-linked-host-ip={ip || undefined}
      >
        <span className="mr-1 shrink-0">{t(LINKED_HOST_LABEL_ID, LINKED_HOST_LABEL)}</span>
        <Link
          className="min-w-0 overflow-hidden text-ellipsis whitespace-nowrap text-[var(--color-primary)] underline underline-offset-2"
          href={href}
          data-linked-host-name=""
        >
          {hostname}
        </Link>
      </span>
    );
  }
  return withTip(
    <span
      className="shrink-0 text-[var(--color-text-3)]"
      data-linked-host="unlinked"
      data-mysql-identity-host="unlinked"
      data-linked-host-ip={ip || undefined}
    >
      {t(LINKED_HOST_UNLINKED_ID, LINKED_HOST_UNLINKED)}
    </span>
  );
}
