'use client';

import type { ReactNode } from 'react';

interface OrgScopeContentProps {
  scopeKey: string;
  children: ReactNode;
}

export function OrgScopeContent({ scopeKey, children }: OrgScopeContentProps) {
  return (
    <div key={scopeKey} className="flex h-full min-h-0 w-full flex-1 flex-col">
      {children}
    </div>
  );
}
