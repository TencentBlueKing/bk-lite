import { afterEach, expect, it, vi } from 'vitest';
import ItsmLayout from './layout';

vi.mock('./settings/runtime-settings', () => ({ ItsmRuntimeSettingsProvider: () => null }));
vi.mock('next/navigation', () => ({
  notFound() { throw new Error('not-found'); },
}));

afterEach(() => vi.unstubAllEnvs());

it.each([undefined, 'false', '1'])('未启用服务台时拦截门户直链 %s', value => {
  vi.stubEnv('ITSP_ENABLED', value);
  expect(() => ItsmLayout({ children: 'portal' })).toThrow('not-found');
});

it('同一构建可以在运行时启用服务台', () => {
  vi.stubEnv('ITSP_ENABLED', 'true');
  expect(ItsmLayout({ children: 'portal' }).props.children.props.children).toBe('portal');
});
