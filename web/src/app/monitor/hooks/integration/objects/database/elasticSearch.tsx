import { basicObjectConfig } from '../basicObjectConfig';

export const useElasticSearchConfig = basicObjectConfig('elasticsearch', {
  'ElasticSearch-Exporter': 'exporter',
  ElasticSearch: 'database'
});
