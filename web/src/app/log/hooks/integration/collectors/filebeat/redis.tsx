import { createFlatFilebeatConfig } from './flatFilebeatConfig';
import { normalizePasswordWhitespace } from '@/components/password/normalizePasswordWhitespace';

export const useRedisFilebeatConfig = createFlatFilebeatConfig({
  collectType: 'redis',
  icon: 'mm-redis_Redis',
  sections: [
    {
      form: 'log',
      initialEnabled: true,
      title: 'log.integration.redisServerLog',
      description: 'log.integration.redisServerLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/redis/redis-server.log'], hint: 'log.integration.redisLogPathHint', placeholder: '/var/log/redis/redis-server.log' }
      ]
    },
    {
      form: 'slowlog',
      initialEnabled: false,
      title: 'log.integration.redisSlowLog',
      description: 'log.integration.redisSlowLogDesc',
      fields: [
        { name: 'hosts', initial: [], label: 'log.integration.redisHost', hint: 'log.integration.redisHostHint', placeholder: 'localhost:6379', outerClass: 'mb-[16px]' },
        { name: 'password', initial: '', label: 'log.integration.redisPassword', hint: 'log.integration.redisPasswordHint', placeholder: 'log.integration.redisPasswordPlaceholder', required: false }
      ]
    }
  ],
  editFormItems: true,
  normalizePassword: (value) => typeof value === 'string' ? normalizePasswordWhitespace(value).value : ''
});
