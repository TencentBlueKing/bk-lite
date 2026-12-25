import { instanceConfig, readFlag, type RawInstance as Raw } from './instances';

type DatabaseTool = 'postgres' | 'mssql' | 'mysql' | 'oracle';

function portNumber(value: unknown, fallback: number) {
  if (typeof value === 'number') return value;
  const port = typeof value === 'string' ? parseInt(value, 10) : NaN;
  return Number.isNaN(port) ? fallback : port;
}

const login = (raw: Raw) => ({ user: String(raw.user || ''), password: String(raw.password || '') });

function database<T extends DatabaseTool, Data extends ReturnType<typeof login>>(
  tool: T, prefix: string, port: number, fields: (raw: Raw) => Data,
) {
  const target = tool === 'oracle' ? 'service_name' : 'database';
  const config = instanceConfig(tool, prefix, ['host', 'port', target, 'user', 'password'], (raw) => ({
    host: String(raw.host || ''), port: portNumber(raw.port, port), ...fields(raw),
  }));
  return { tool, port, ...config };
}

export const postgres = database('postgres', 'PostgreSQL - ', 5432, (raw) => ({
  database: String(raw.database || 'postgres'), ...login(raw),
}));
export const mssql = database('mssql', 'MSSQL - ', 1433, (raw) => ({
  database: String(raw.database || 'master'), ...login(raw),
}));
export const oracle = database('oracle', 'Oracle - ', 1521, (raw) => ({
  service_name: String(raw.service_name || ''), ...login(raw), nls_lang: String(raw.nls_lang || ''),
}));
export const mysql = database('mysql', 'MySQL - ', 3306, (raw) => ({
  database: String(raw.database || ''),
  ...login(raw),
  charset: String(raw.charset || 'utf8mb4'),
  collation: String(raw.collation || 'utf8mb4_unicode_ci'),
  ssl: readFlag(raw.ssl),
  ssl_ca: String(raw.ssl_ca || ''),
  ssl_cert: String(raw.ssl_cert || ''),
  ssl_key: String(raw.ssl_key || ''),
}));

export type Database = typeof postgres | typeof mssql | typeof oracle | typeof mysql;
export type DatabaseInstance = ReturnType<Database['create']>;
