import { basicObjectConfig } from '../basicObjectConfig';

export const useMssqlConfig = basicObjectConfig('mssql', {
  'MSSQL-Exporter': 'exporter',
  MSSQL: 'database',
});
