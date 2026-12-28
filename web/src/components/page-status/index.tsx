'use client';

import React from 'react';
import Image from 'next/image';
import Link from 'next/link';

export interface PageStatusProps {
  code?: React.ReactNode;
  title: React.ReactNode;
  description?: React.ReactNode;
  actionHref?: string;
  actionLabel?: React.ReactNode;
  imageSrc?: string;
  imageAlt?: string;
  className?: string;
}

const PageStatus: React.FC<PageStatusProps> = ({
  code,
  title,
  description,
  actionHref,
  actionLabel,
  imageSrc = '/page-tip.gif',
  imageAlt = 'Page status illustration',
  className = '',
}) => {
  return (
    <div
      className={[
        'flex h-full min-h-0 w-full flex-1 items-center justify-center',
        className,
      ].filter(Boolean).join(' ')}
    >
      <div className="flex max-w-full items-center gap-12">
        <div className="flex min-w-0 flex-col items-start">
          {code ? (
            <div className="text-[72px] font-semibold tabular-nums leading-none text-[var(--color-text-1)]">
              {code}
            </div>
          ) : null}
          <div className={`${code ? 'mt-4' : ''} text-[18px] leading-7 text-[var(--color-text-2)]`}>
            {title}
          </div>
          {description ? (
            <div className="mt-2 text-[18px] leading-7 text-[var(--color-text-3)]">
              {description}
            </div>
          ) : null}
          {actionHref && actionLabel ? (
            <Link
              href={actionHref}
              className="mt-6 text-[18px] text-[var(--color-link)] hover:underline"
            >
              {actionLabel}
            </Link>
          ) : null}
        </div>

        <Image
          src={imageSrc}
          alt={imageAlt}
          width={313}
          height={428}
          className="h-[400px] w-auto shrink-0"
        />
      </div>
    </div>
  );
};

export default PageStatus;
