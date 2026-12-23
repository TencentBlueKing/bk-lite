import { createFlatFilebeatConfig } from './flatFilebeatConfig';

export const useMongodbFilebeatConfig = createFlatFilebeatConfig({
  collectType: 'mongodb',
  icon: 'mm-mongodb_Mongodb',
  sections: [
    {
      form: 'log',
      fixed: true,
      initialEnabled: true,
      title: 'log.integration.mongodbServerLog',
      description: 'log.integration.mongodbServerLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/mongodb/mongod.log'], hint: 'log.integration.mongodbLogPathHint', placeholder: '/var/log/mongodb/mongod.log' }
      ]
    }
  ]
});
