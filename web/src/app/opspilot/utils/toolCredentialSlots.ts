export const MANUAL_OPTION_VALUE = '__credential_manual__';

export type CredentialSource = 'manual' | 'vault';
export type AccountMode = 'sql' | 'token';

export type ConnectionTool =
  | 'mysql'
  | 'postgres'
  | 'oracle'
  | 'mssql'
  | 'jenkins'
  | 'activedirectory'
  | 'redis'
  | 'elasticsearch'
  | 'kubernetes'
  | 'ssh';

type SlotKind = 'sql' | 'token' | 'ssh' | 'kubeconfig' | 'tls_client' | 'jenkins';

export interface PickerSlot {
  type: SlotKind;
  category: 'database' | 'other' | 'host' | 'middleware';
}

export interface AccountSlot {
  source: CredentialSource;
  credentialId: string;
  credentialName: string;
}

export interface SlotFields {
  credential_source: CredentialSource;
  credential_id: string;
  credential_name: string;
  tls_credential_source: CredentialSource;
  tls_credential_id: string;
  tls_credential_name: string;
}

const PICKER: Record<SlotKind, PickerSlot> = {
  sql: { type: 'sql', category: 'database' },
  token: { type: 'token', category: 'other' },
  ssh: { type: 'ssh', category: 'host' },
  kubeconfig: { type: 'kubeconfig', category: 'middleware' },
  tls_client: { type: 'tls_client', category: 'other' },
  jenkins: { type: 'jenkins', category: 'middleware' },
};

const FIXED_ACCOUNT: Record<Exclude<ConnectionTool, 'redis' | 'elasticsearch'>, SlotKind> = {
  mysql: 'sql',
  postgres: 'sql',
  oracle: 'sql',
  mssql: 'sql',
  jenkins: 'jenkins',
  activedirectory: 'sql',
  kubernetes: 'kubeconfig',
  ssh: 'ssh',
};

const CERTIFICATE_TOOLS = new Set<ConnectionTool>(['mysql', 'redis', 'elasticsearch']);

const ACCOUNT_SECRETS: Record<ConnectionTool, readonly string[]> = {
  mysql: ['user', 'password'],
  postgres: ['user', 'password'],
  oracle: ['user', 'password'],
  mssql: ['user', 'password'],
  jenkins: ['jenkins_username', 'jenkins_password'],
  activedirectory: ['bind_dn', 'bind_password'],
  redis: ['username', 'password'],
  elasticsearch: ['username', 'password', 'api_key'],
  kubernetes: ['kubeconfig_data'],
  ssh: [],
};

const CERTIFICATE_SECRETS: Partial<Record<ConnectionTool, readonly string[]>> = {
  mysql: ['ssl_ca', 'ssl_cert', 'ssl_key'],
  redis: ['ssl_ca_certs', 'ssl_certfile', 'ssl_keyfile'],
  elasticsearch: ['ca_certs', 'client_cert', 'client_key'],
};

const USER_KEYS = new Set(['user', 'username']);

function slotFor(kind: SlotKind): PickerSlot {
  return PICKER[kind];
}

export function accountPicker(
  tool: ConnectionTool,
  options?: { accountMode?: AccountMode; apiKeyMode?: boolean },
): PickerSlot {
  if (tool === 'redis') return slotFor(options?.accountMode === 'sql' ? 'sql' : 'token');
  if (tool === 'elasticsearch') return slotFor(options?.apiKeyMode ? 'token' : 'sql');
  return slotFor(FIXED_ACCOUNT[tool]);
}

export function certificatePicker(tool: ConnectionTool): PickerSlot | null {
  if (!CERTIFICATE_TOOLS.has(tool)) return null;
  return slotFor('tls_client');
}

export function loneSecretPicker(): PickerSlot {
  return slotFor('token');
}

export function userPasswordPicker(): PickerSlot {
  return slotFor('sql');
}

export function mcpAuthTokenPicker(): PickerSlot {
  return slotFor('token');
}

export function blankSlotFields(): SlotFields {
  return {
    credential_source: 'manual',
    credential_id: '',
    credential_name: '',
    tls_credential_source: 'manual',
    tls_credential_id: '',
    tls_credential_name: '',
  };
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

export function readSlotFields(raw: Record<string, unknown>): SlotFields {
  const accountId = text(raw.credential_id).trim();
  const accountVault = raw.credential_source === 'vault' && accountId !== '';
  const certificateId = text(raw.tls_credential_id).trim();
  const certificateVault = raw.tls_credential_source === 'vault' && certificateId !== '';
  return {
    credential_source: accountVault ? 'vault' : 'manual',
    credential_id: accountVault ? accountId : '',
    credential_name: accountVault ? text(raw.credential_name) : '',
    tls_credential_source: certificateVault ? 'vault' : 'manual',
    tls_credential_id: certificateVault ? certificateId : '',
    tls_credential_name: certificateVault ? text(raw.tls_credential_name) : '',
  };
}

export function readAccountMode(raw: Record<string, unknown>): AccountMode {
  if (raw.account_mode === 'sql' || raw.account_mode === 'token') return raw.account_mode;
  return text(raw.username).trim() ? 'sql' : 'token';
}

export function readApiKeyMode(raw: Record<string, unknown>): boolean {
  if (typeof raw.api_key_mode === 'boolean') return raw.api_key_mode;
  if (typeof raw.api_key_mode === 'string') {
    return ['1', 'true', 'yes', 'on'].includes(raw.api_key_mode.trim().toLowerCase());
  }
  return text(raw.api_key).trim() !== '' && text(raw.username).trim() === '';
}

export function accountChoicePatch(tool: ConnectionTool, choice: AccountSlot): Record<string, string> {
  const patch: Record<string, string> = {
    credential_source: choice.source,
    credential_id: choice.source === 'vault' ? choice.credentialId : '',
    credential_name: choice.source === 'vault' ? choice.credentialName : '',
  };
  if (choice.source === 'vault') {
    for (const key of ACCOUNT_SECRETS[tool]) patch[key] = '';
  }
  return patch;
}

export function certificateChoicePatch(tool: ConnectionTool, choice: AccountSlot): Record<string, string> {
  const patch: Record<string, string> = {
    tls_credential_source: choice.source,
    tls_credential_id: choice.source === 'vault' ? choice.credentialId : '',
    tls_credential_name: choice.source === 'vault' ? choice.credentialName : '',
  };
  if (choice.source === 'vault') {
    for (const key of CERTIFICATE_SECRETS[tool] || []) patch[key] = '';
  }
  return patch;
}

export function accountModePatch(
  tool: 'redis' | 'elasticsearch',
  mode: AccountMode,
): Record<string, string | boolean> {
  const patch: Record<string, string | boolean> = {
    account_mode: mode,
    credential_source: 'manual',
    credential_id: '',
    credential_name: '',
  };
  if (tool === 'redis') {
    if (mode === 'token') patch.username = '';
    return patch;
  }
  patch.api_key_mode = mode === 'token';
  if (mode === 'token') {
    patch.username = '';
    patch.password = '';
  } else {
    patch.api_key = '';
  }
  return patch;
}

// 实例表单是具名接口，没有字符串索引，赋给 Record<string, unknown> 会让 next build 失败。
export function incompleteVaultSlot(tool: ConnectionTool, record: SlotFields): boolean {
  if (record.credential_source === 'vault' && !text(record.credential_id).trim()) return true;
  if (certificatePicker(tool) && record.tls_credential_source === 'vault' && !text(record.tls_credential_id).trim()) {
    return true;
  }
  return false;
}

function writeSlot(
  target: Record<string, unknown>,
  sourceKey: string,
  idKey: string,
  nameKey: string,
  source: unknown,
  id: unknown,
  name: unknown,
  secretKeys: readonly string[],
) {
  const credentialId = text(id).trim();
  if (source === 'vault' && credentialId) {
    target[sourceKey] = 'vault';
    target[idKey] = credentialId;
    target[nameKey] = text(name);
    for (const key of secretKeys) delete target[key];
    return;
  }
  target[sourceKey] = 'manual';
  delete target[idKey];
  delete target[nameKey];
}

export function sealConnectionRecord(tool: ConnectionTool, record: object): Record<string, unknown> {
  const next: Record<string, unknown> = { ...(record as Record<string, unknown>) };
  delete next.testStatus;
  delete next.credential_actor;
  delete next.tls_credential_actor;
  const redisMode = tool === 'redis' ? readAccountMode(next) : undefined;
  const apiKeyMode = tool === 'elasticsearch' ? readApiKeyMode(next) : undefined;
  writeSlot(
    next,
    'credential_source',
    'credential_id',
    'credential_name',
    next.credential_source,
    next.credential_id,
    next.credential_name,
    ACCOUNT_SECRETS[tool],
  );
  if (certificatePicker(tool)) {
    writeSlot(
      next,
      'tls_credential_source',
      'tls_credential_id',
      'tls_credential_name',
      next.tls_credential_source,
      next.tls_credential_id,
      next.tls_credential_name,
      CERTIFICATE_SECRETS[tool] || [],
    );
  } else {
    delete next.tls_credential_source;
    delete next.tls_credential_id;
    delete next.tls_credential_name;
    delete next.tls_credential_actor;
  }
  if (tool === 'redis' && redisMode) {
    next.account_mode = redisMode;
    if (redisMode === 'token' || next.credential_source === 'vault') delete next.username;
    if (next.credential_source === 'vault') delete next.password;
  } else {
    delete next.account_mode;
  }
  if (tool === 'elasticsearch') {
    next.api_key_mode = Boolean(apiKeyMode);
    next.account_mode = apiKeyMode ? 'token' : 'sql';
    if (next.credential_source === 'vault') {
      delete next.username;
      delete next.password;
      delete next.api_key;
    }
  } else {
    delete next.api_key_mode;
  }
  return next;
}

export interface KwargField {
  key: string;
  value?: unknown;
  type?: string;
  description?: string;
  isRequired?: boolean;
  credential_source?: string;
  credential_id?: string;
  credential_name?: string;
  credential_actor?: unknown;
}

export interface KwargSlotPlan {
  picker: PickerSlot;
  secretIndexes: number[];
}

export function kwargSlotPlan(fields: { key?: string; type?: string }[]): (KwargSlotPlan | null)[] {
  const plan: (KwargSlotPlan | null)[] = fields.map(() => null);
  const passwords = fields
    .map((field, index) => ({ field, index }))
    .filter(({ field }) => field.type === 'password');
  const userIndex = fields.findIndex((field) => (
    field.type !== 'password' && USER_KEYS.has(text(field.key).trim().toLowerCase())
  ));
  const namedPassword = passwords.filter(({ field }) => text(field.key).trim().toLowerCase() === 'password');
  const paired = userIndex >= 0 && namedPassword.length === 1;
  passwords.forEach(({ field, index }) => {
    const key = text(field.key).trim().toLowerCase();
    if (key === 'auth_token') {
      plan[index] = { picker: mcpAuthTokenPicker(), secretIndexes: [index] };
      return;
    }
    if (paired && namedPassword[0].index === index) {
      plan[index] = { picker: userPasswordPicker(), secretIndexes: [userIndex, index] };
      return;
    }
    plan[index] = { picker: loneSecretPicker(), secretIndexes: [index] };
  });
  return plan;
}

export function kwargValueHidden(fields: { key?: string; type?: string; credential_source?: string; credential_id?: string }[], index: number): boolean {
  const plan = kwargSlotPlan(fields);
  return plan.some((slot, slotIndex) => {
    if (!slot || !slot.secretIndexes.includes(index)) return false;
    const anchor = fields[slotIndex];
    return anchor?.credential_source === 'vault' && text(anchor.credential_id).trim() !== '';
  });
}

export function sealKwargList<T extends KwargField>(fields: T[]): T[] {
  const plan = kwargSlotPlan(fields);
  const hiddenValues = new Set<number>();
  plan.forEach((slot, index) => {
    if (!slot) return;
    const anchor = fields[index];
    if (anchor?.credential_source === 'vault' && text(anchor.credential_id).trim()) {
      slot.secretIndexes.forEach((secretIndex) => hiddenValues.add(secretIndex));
    }
  });
  return fields.map((field, index) => {
    const next: T = { ...field };
    delete next.credential_actor;
    const slot = plan[index];
    if (!slot) {
      delete next.credential_source;
      delete next.credential_id;
      delete next.credential_name;
      if (hiddenValues.has(index)) delete next.value;
      return next;
    }
    const credentialId = text(field.credential_id).trim();
    if (field.credential_source === 'vault' && credentialId) {
      next.credential_source = 'vault';
      next.credential_id = credentialId;
      next.credential_name = text(field.credential_name);
      delete next.value;
      return next;
    }
    next.credential_source = 'manual';
    delete next.credential_id;
    delete next.credential_name;
    return next;
  });
}
