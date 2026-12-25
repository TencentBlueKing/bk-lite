import { describe, expect, it } from 'vitest';
import {
  isSensitiveEndpointChanged,
  libraryConnectionConfig,
  PASSWORD_PLACEHOLDER,
} from '../../connectionConfig';

const t = (key: string) => key;

describe('connection library config', () => {
  it.each([
    ['mysql', 'basic', 'password'],
    ['postgresql', 'basic', 'password'],
    ['elasticsearch', 'basic', 'password'],
    ['elasticsearch', 'api_key', 'api_key'],
  ] as const)('keeps draft and saved %s %s credentials separate', (type, auth, field) => {
    const values = { auth_type: auth, password: ' ', api_key: ' ' };
    const draft = libraryConnectionConfig(type, values, 'test', t);
    const created = libraryConnectionConfig(type, values, 'create', t);
    const saved = libraryConnectionConfig(type, values, 'update', t);
    expect(draft[field]).toBe(' ');
    expect(created).toEqual(draft);
    expect(saved[field]).toBe(PASSWORD_PLACEHOLDER);
    expect(saved).not.toHaveProperty(field === 'password' ? 'api_key' : 'password');
    expect(isSensitiveEndpointChanged(type, draft, saved)).toBe(false);
    expect(isSensitiveEndpointChanged(type, saved, { ...draft, [field]: 'edited' })).toBe(true);
  });

  it('discards unused elastic credentials and distinguishes endpoint changes from timeout edits', () => {
    const values = { auth_type: 'none', index: 'logs', password: 'unused', api_key: 'unused' };
    const config = libraryConnectionConfig('elasticsearch', values, 'update', t);
    expect(config).not.toHaveProperty('password');
    expect(config).not.toHaveProperty('api_key');
    expect(isSensitiveEndpointChanged('elasticsearch', config, { ...config, timeout_seconds: 5 })).toBe(false);
    expect(isSensitiveEndpointChanged('elasticsearch', config, { ...config, index: 'events' })).toBe(true);
  });

  it('preserves legacy REST URLs and requires confirmation when headers change', () => {
    const prev = { url: 'https://example.invalid' };
    const values = { base_url: prev.url, headersText: '{}' };
    const config = libraryConnectionConfig('rest_api', values, 'test', t);
    expect(isSensitiveEndpointChanged('rest_api', prev, config)).toBe(false);
    expect(isSensitiveEndpointChanged('rest_api', prev, { ...config, headers: { Accept: 'text/plain' } })).toBe(true);
    expect(() => libraryConnectionConfig('rest_api', { ...values, headersText: '[]' }, 'test', t))
      .toThrow('dataSource.headersdataSource.jsonObjectRequired');
  });
});
