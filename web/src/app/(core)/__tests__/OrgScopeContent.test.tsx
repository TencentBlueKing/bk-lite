import React, { useEffect } from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { OrgScopeContent } from '@/app/(core)/OrgScopeContent';

afterEach(() => {
  cleanup();
});

describe('OrgScopeContent', () => {
  it('remounts the subtree when scopeKey changes', () => {
    let mounts = 0;
    const Child = () => {
      useEffect(() => {
        mounts += 1;
      }, []);
      return <span>page</span>;
    };

    const { rerender } = render(
      <OrgScopeContent scopeKey="stable">
        <Child />
      </OrgScopeContent>,
    );
    expect(mounts).toBe(1);

    rerender(
      <OrgScopeContent scopeKey="1074:1">
        <Child />
      </OrgScopeContent>,
    );
    expect(mounts).toBe(2);

    rerender(
      <OrgScopeContent scopeKey="1074:1">
        <Child />
      </OrgScopeContent>,
    );
    expect(mounts).toBe(2);
  });
});
