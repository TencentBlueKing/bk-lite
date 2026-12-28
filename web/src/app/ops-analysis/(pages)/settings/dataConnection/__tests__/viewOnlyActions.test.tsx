import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import fs from 'node:fs';
import OperateModal from '../operateModal';
import type { DataConnectionItem } from '@/app/ops-analysis/types/dataConnection';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ selectedGroup: { id: 1 } }),
}));
vi.mock('@/hooks/useUnsavedConfirm', () => ({
  default: () => (_dirty: boolean, onClose: () => void) => onClose(),
}));
vi.mock('@/components/group-tree-select', () => ({
  default: () => <div>groups</div>,
}));
vi.mock('@/app/ops-analysis/api/dataConnection', () => ({
  useDataConnectionApi: () => ({
    createDataConnection: vi.fn(),
    updateDataConnection: vi.fn(),
    getDataConnectionReferences: vi.fn(),
    testDataConnectionConfig: vi.fn(),
    testDataConnectionDraft: vi.fn(),
  }),
}));

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
});

afterEach(cleanup);

const row: DataConnectionItem = {
  id: 3,
  name: '只读连接',
  connection_type: 'mysql',
  groups: [1],
  is_active: true,
  config: { host: 'db.example.com', port: 3306, database: 'app', username: 'reader' },
  permissions: ['View'],
};

describe('data connection view-only actions', () => {
  it('offers a view entry on rows without Operate', () => {
    const page = fs.readFileSync(
      'src/app/ops-analysis/(pages)/settings/dataConnection/page.tsx',
      'utf8',
    );
    expect(page).toContain("handleEdit('view', row)");
    expect(page).toContain("t('common.view')");
  });

  it('opens a read-only drawer without save or test connection', () => {
    render(
      <OperateModal
        open
        mode="view"
        currentRow={row}
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByDisplayValue('只读连接')).toHaveProperty('disabled', true);
    expect(screen.queryByRole('button', { name: 'dataSource.testConnection' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'common.confirm' })).toBeNull();
    expect(screen.getByRole('button', { name: 'common.close' })).toBeTruthy();
  });
});
