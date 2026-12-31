import React from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Detail from '@/app/node-manager/components/sidecar/detail';

const pathname = { current: '/node-manager/collector/detail' };

vi.mock('next/navigation', () => ({
  usePathname: () => pathname.current,
}));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/utils/request', () => ({ default: () => ({ isLoading: false }) }));
vi.mock('@/app/node-manager/api', () => ({
  default: () => ({
    getPackageList: vi.fn().mockResolvedValue({ items: [], count: 0 }),
    deletePackage: vi.fn(),
  }),
}));
vi.mock('@/app/node-manager/hooks', () => ({
  useDetailColumns: () => [],
}));
vi.mock('@/components/custom-table', () => ({
  default: () => <div>package-table</div>,
}));
vi.mock('@/components/permission/PermissionButton', () => ({
  default: ({ children }: { children: React.ReactNode }) => <button>{children}</button>,
}));
vi.mock('@/app/node-manager/components/sidecar/collectorModal', () => ({
  default: React.forwardRef(function CollectorModal() {
    return null;
  }),
}));

afterEach(() => {
  cleanup();
  pathname.current = '/node-manager/collector/detail';
});

describe('package detail upload entry', () => {
  it('hides collector detail upload and keeps controller detail upload', async () => {
    const collectorView = render(<Detail />);
    expect(collectorView.queryByText('node-manager.packetManage.uploadPackage')).toBeNull();
    expect(collectorView.getByText('package-table')).toBeTruthy();
    collectorView.unmount();

    pathname.current = '/node-manager/controller/detail';
    const controllerView = render(<Detail />);
    expect(controllerView.getByText('node-manager.packetManage.uploadPackage')).toBeTruthy();
  });
});
