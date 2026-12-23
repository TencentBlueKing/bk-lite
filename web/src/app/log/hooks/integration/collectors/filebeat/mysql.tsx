import { createFlatFilebeatConfig } from './flatFilebeatConfig';

export const useMysqlFilebeatConfig = createFlatFilebeatConfig({
  collectType: 'mysql',
  icon: 'mm-mysql_Mysql',
  sections: [
    {
      form: 'error_log',
      module: 'error',
      flat: 'error',
      initialEnabled: true,
      title: 'log.integration.mysqlErrorLog',
      description: 'log.integration.mysqlErrorLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/mysql/error.log'], hint: 'log.integration.mysqlErrorLogPathHint', placeholder: '/var/log/mysql/error.log' }
      ]
    },
    {
      form: 'slowlog',
      hideable: true,
      initialEnabled: false,
      title: 'log.integration.mysqlSlowLog',
      description: 'log.integration.mysqlSlowLogDesc',
      fields: [
        { name: 'paths', initial: [], hint: 'log.integration.mysqlSlowLogPathHint', placeholder: '/var/log/mysql/mysql-slow.log' }
      ]
    }
  ]
});
