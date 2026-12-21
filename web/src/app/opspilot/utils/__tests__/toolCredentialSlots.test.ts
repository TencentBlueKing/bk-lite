import { describe, expect, it } from 'vitest';
import {
  MANUAL_OPTION_VALUE,
  accountModePatch,
  accountPicker,
  certificatePicker,
  kwargSlotPlan,
  loneSecretPicker,
  mcpAuthTokenPicker,
  sealConnectionRecord,
  sealKwargList,
} from '../toolCredentialSlots';

describe('tool credential slots', () => {
  it('keeps the manual option value used by the monitor field', () => {
    expect(MANUAL_OPTION_VALUE).toBe('__credential_manual__');
  });

  it('maps each connection to one shared picker kind', () => {
    expect(accountPicker('mysql')).toEqual({ type: 'sql', category: 'database' });
    expect(accountPicker('postgres')).toEqual({ type: 'sql', category: 'database' });
    expect(accountPicker('oracle')).toEqual({ type: 'sql', category: 'database' });
    expect(accountPicker('mssql')).toEqual({ type: 'sql', category: 'database' });
    expect(accountPicker('jenkins')).toEqual({ type: 'jenkins', category: 'middleware' });
    expect(accountPicker('activedirectory')).toEqual({ type: 'sql', category: 'database' });
    expect(accountPicker('redis')).toEqual({ type: 'token', category: 'other' });
    expect(accountPicker('redis', { accountMode: 'sql' })).toEqual({ type: 'sql', category: 'database' });
    expect(accountPicker('elasticsearch')).toEqual({ type: 'sql', category: 'database' });
    expect(accountPicker('elasticsearch', { apiKeyMode: true })).toEqual({ type: 'token', category: 'other' });
    expect(accountPicker('ssh')).toEqual({ type: 'ssh', category: 'host' });
    expect(accountPicker('kubernetes')).toEqual({ type: 'kubeconfig', category: 'middleware' });
    expect(certificatePicker('mysql')).toEqual({ type: 'tls_client', category: 'other' });
    expect(certificatePicker('redis')).toEqual({ type: 'tls_client', category: 'other' });
    expect(certificatePicker('elasticsearch')).toEqual({ type: 'tls_client', category: 'other' });
    expect(certificatePicker('jenkins')).toBeNull();
    expect(loneSecretPicker()).toEqual({ type: 'token', category: 'other' });
    expect(mcpAuthTokenPicker()).toEqual({ type: 'token', category: 'other' });
  });

  it('drops the previous account reference when the account mode changes and leaves the certificate', () => {
    const switched = {
      ...accountModePatch('redis', 'token'),
      url: 'redis://localhost',
      password: 'secret',
      tls_credential_source: 'vault',
      tls_credential_id: 'tls-1',
      tls_credential_name: '证书',
    };
    const sealed = sealConnectionRecord('redis', switched);
    expect(sealed.account_mode).toBe('token');
    expect(sealed.credential_source).toBe('manual');
    expect(sealed.tls_credential_id).toBe('tls-1');
    expect(sealed).not.toHaveProperty('credential_id');
    expect(sealed).not.toHaveProperty('username');
  });

  it('seals a vault choice without secrets and a manual choice without a credential id', () => {
    const vault = sealConnectionRecord('mysql', {
      user: 'root',
      password: 'secret',
      credential_source: 'vault',
      credential_id: 'crd-1',
      credential_name: '生产库',
      credential_actor: 'editor-1',
      ssl_ca: 'PEM',
    });
    expect(vault).toMatchObject({ credential_id: 'crd-1', credential_name: '生产库', ssl_ca: 'PEM' });
    expect(vault).not.toHaveProperty('user');
    expect(vault).not.toHaveProperty('password');
    expect(vault).not.toHaveProperty('credential_actor');

    const manual = sealConnectionRecord('mysql', {
      user: 'root',
      password: 'secret',
      credential_source: 'manual',
      credential_id: 'crd-1',
      credential_actor: 'editor-1',
    });
    expect(manual.password).toBe('secret');
    expect(manual).not.toHaveProperty('credential_id');
    expect(manual).not.toHaveProperty('credential_actor');
  });

  it('gives a user and password one sql slot and each other secret its own token slot', () => {
    const plan = kwargSlotPlan([
      { key: 'username', type: 'text' },
      { key: 'password', type: 'password' },
      { key: 'auth_token', type: 'password' },
      { key: 'client_secret', type: 'password' },
    ]);
    expect(plan[1]).toMatchObject({ picker: { type: 'sql', category: 'database' }, secretIndexes: [0, 1] });
    expect(plan[2]).toMatchObject({ picker: { type: 'token', category: 'other' }, secretIndexes: [2] });
    expect(plan[3]).toMatchObject({ picker: { type: 'token', category: 'other' }, secretIndexes: [3] });

    const sealed = sealKwargList([
      { key: 'username', type: 'text', value: 'alice' },
      {
        key: 'password',
        type: 'password',
        value: 'secret',
        credential_source: 'vault',
        credential_id: 'crd-1',
        credential_name: '账号',
        credential_actor: 'editor-1',
      },
    ]);
    expect(sealed[0]).not.toHaveProperty('value');
    expect(sealed[1]).not.toHaveProperty('value');
    expect(sealed[1]).not.toHaveProperty('credential_actor');
    expect(sealed[1].credential_id).toBe('crd-1');
    const token = sealKwargList([
      { key: 'auth_token', type: 'password', value: 'token-value', credential_source: 'manual', credential_id: 'crd-2', credential_actor: 'editor-1' },
    ]);
    expect(token[0].value).toBe('token-value');
    expect(token[0]).not.toHaveProperty('credential_id');
    expect(token[0]).not.toHaveProperty('credential_actor');
  });
});
