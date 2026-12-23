import { createFlatFilebeatConfig } from './flatFilebeatConfig';

export const usePostgresqlFilebeatConfig = createFlatFilebeatConfig({
  collectType: 'postgresql',
  icon: 'mm-postgresql_Postgresql',
  sections: [
    {
      form: 'log',
      fixed: true,
      initialEnabled: true,
      title: 'log.integration.postgresqlServerLog',
      description: 'log.integration.postgresqlServerLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/postgresql/postgresql-14-main.log'], hint: 'log.integration.postgresqlLogPathHint', placeholder: '/var/log/postgresql/postgresql-14-main.log', labelClass: 'flex items-center whitespace-nowrap mr-[10px]' }
      ]
    }
  ]
});
