import { basicObjectConfig } from '../basicObjectConfig';

export const useMongoDBConfig = basicObjectConfig('mongodb', {
  'Mongodb-Exporter': 'exporter',
  MongoDB: 'database',
});
