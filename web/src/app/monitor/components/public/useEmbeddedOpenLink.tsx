'use client';

import React, { useEffect } from 'react';
import { Button } from 'antd';

export function EmbeddedOpenLink({
  href,
  label,
  disabled = false,
}: {
  href: string;
  label: string;
  /** Visible, but not an anchor, until the href can locate the target object. */
  disabled?: boolean;
}) {
  if (!disabled && !href) return null;
  if (disabled || !href) {
    return (
      <Button type="link" disabled>
        {label}
      </Button>
    );
  }
  return (
    <Button type="link" href={href} target="_blank" rel="noopener noreferrer">
      {label}
    </Button>
  );
}

/** Puts the new-tab link on the host toolbar when a callback is provided. */
export function useEmbeddedOpenAction({
  href,
  label,
  hide,
  disabled = false,
  onHeaderAction,
}: {
  href: string;
  label: string;
  hide?: boolean;
  /** Keep the entry visible without navigation until href can locate the object. */
  disabled?: boolean;
  onHeaderAction?: (action: React.ReactNode) => void;
}): React.ReactNode {
  const show = !hide && (disabled || Boolean(href));
  useEffect(() => {
    if (!onHeaderAction) return undefined;
    if (!show) {
      onHeaderAction(null);
      return undefined;
    }
    onHeaderAction(
      <EmbeddedOpenLink href={href} label={label} disabled={disabled || !href} />,
    );
    return () => {
      onHeaderAction(null);
    };
  }, [disabled, href, label, onHeaderAction, show]);

  if (!show || onHeaderAction) return null;
  return (
    <div className="flex shrink-0 justify-end">
      <EmbeddedOpenLink href={href} label={label} disabled={disabled || !href} />
    </div>
  );
}
