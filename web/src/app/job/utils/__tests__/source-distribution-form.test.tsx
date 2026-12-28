import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import FileDistribution from '../../(pages)/execution/file-dist/page';

const api = vi.hoisted(() => ({ createFileDistribution: vi.fn().mockResolvedValue({ id: 8 }), getEnabledDangerousPaths: vi.fn().mockResolvedValue({}) }));
vi.mock('@/app/job/api', () => ({ default: () => api }));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/components/permission', () => ({ default: ({ children }: React.PropsWithChildren) => <>{children}</> }));
vi.mock('@/app/job/components/jobHostSelectionModalRuntime', () => ({
  default: ({ open, onConfirm }: { open: boolean; onConfirm: (keys: string[], hosts: { key: string; ipAddress: string; hostName: string }[]) => void }) => open ? <>
    {[1, 2].map(n => <button key={n} onClick={() => {
      const hosts = Array.from({ length: n }, (_, i) => ({ key: String(i + 1), hostName: 'src', ipAddress: `10.0.0.${i + 1}` }));
      onConfirm(hosts.map(s => s.key), hosts);
    }}>choose-{n}</button>)}
  </> : null,
}));

it('blocks a single overlap, allows cross-host pairs, remembers a manual grouping choice and submits the actual form', async () => {
  window.matchMedia = vi.fn().mockReturnValue({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
  window.sessionStorage.setItem('job.file-dist.replay', JSON.stringify({
    jobName: 'reports', targetPath: '/out', selectedHosts: [{ key: '1', ipAddress: '10.0.0.1' }],
    files: [{ source_kind: 'target', source_target_id: 1, source_target_ip: '10.0.0.1', source_file_path: '/in/*.csv' }],
  }));
  render(<FileDistribution />);
  const submit = screen.getByRole('button', { name: 'job.executeNow' }) as HTMLButtonElement;
  expect(submit.disabled).toBe(true);
  const choose = (n: number) => {
    fireEvent.click(screen.getByText('job.selectSourceTarget'));
    fireEvent.click(screen.getByText(`choose-${n}`));
  };
  choose(2);
  const toggle = screen.getByRole('switch');
  expect(toggle.getAttribute('aria-checked')).toBe('true');
  expect(submit.disabled).toBe(false);
  fireEvent.click(toggle);
  choose(1); choose(2);
  expect(screen.getByText('job.groupOverwriteWarning')).toBeTruthy();
  const path = screen.getByPlaceholderText('job.sourceFilePathPlaceholder');
  fireEvent.change(path, { target: { value: '/in/**/*.csv' } });
  expect(submit.disabled).toBe(true);
  fireEvent.change(path, { target: { value: '/in/report.csv' } });
  fireEvent.click(submit);
  await waitFor(() => expect(api.createFileDistribution).toHaveBeenCalledWith(expect.objectContaining({
    source_target_ids: [1, 2], group_by_source: false, source_file_path: '/in/report.csv', target_path: '/out',
  })));
});
