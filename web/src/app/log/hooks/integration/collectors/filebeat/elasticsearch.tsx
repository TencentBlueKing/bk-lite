import { createFlatFilebeatConfig } from './flatFilebeatConfig';

export const useElasticsearchFilebeatConfig = createFlatFilebeatConfig({
  collectType: 'elasticsearch',
  icon: 'mm-elasticsearch_Elasticsearch',
  sections: [
    {
      form: 'server',
      initialEnabled: true,
      title: 'log.integration.esServerLog',
      description: 'log.integration.esServerLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/elasticsearch/*_server.json'], hint: 'log.integration.esServerLogPathHint', placeholder: '/var/log/elasticsearch/*_server.json' }
      ]
    },
    {
      form: 'gc',
      initialEnabled: false,
      title: 'log.integration.esGcLog',
      description: 'log.integration.esGcLogDesc',
      fields: [
        { name: 'paths', initial: [], hint: 'log.integration.esGcLogPathHint', placeholder: '/var/log/elasticsearch/gc.log' }
      ]
    },
    {
      form: 'audit',
      initialEnabled: false,
      title: 'log.integration.esAuditLog',
      description: 'log.integration.esAuditLogDesc',
      fields: [
        { name: 'paths', initial: [], hint: 'log.integration.esAuditLogPathHint', placeholder: '/var/log/elasticsearch/*_audit.json' }
      ]
    },
    {
      form: 'slowlog',
      initialEnabled: false,
      title: 'log.integration.esSlowLog',
      description: 'log.integration.esSlowLogDesc',
      fields: [
        { name: 'paths', initial: [], hint: 'log.integration.esSlowLogPathHint', placeholder: '/var/log/elasticsearch/*_index_search_slowlog.json' }
      ]
    },
    {
      form: 'deprecation',
      initialEnabled: false,
      title: 'log.integration.esDeprecationLog',
      description: 'log.integration.esDeprecationLogDesc',
      fields: [
        { name: 'paths', initial: [], hint: 'log.integration.esDeprecationLogPathHint', placeholder: '/var/log/elasticsearch/*_deprecation.json' }
      ]
    }
  ]
});
