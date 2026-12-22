import type { CredentialListItem } from '@/app/cmdb/types/assetManage';
import { MODEL_ICON_BY_ID } from './modelIcons';

export const BUILD_IN_MODEL = Array.from(MODEL_ICON_BY_ID, ([key, icon]) => ({ key, icon }));

// 值类型
export const ATTR_TYPE_LIST = [
  {
    id: 'str',
    name: 'string',
  },
  {
    id: 'int',
    name: 'number',
  },
  {
    id: 'enum',
    name: 'enumeration',
  },
  {
    id: 'tag',
    name: 'tag',
  },
  {
    id: 'time',
    name: 'time',
  },
  {
    id: 'user',
    name: 'user',
  },
  {
    id: 'pwd',
    name: 'password',
  },
  {
    id: 'bool',
    name: 'boolean',
  },
  {
    id: 'organization',
    name: 'organization',
  },
  {
    id: 'table',
    name: 'table',
  },
  {
    id: 'attachment',
    name: 'attachment',
  },
  {
    id: 'image',
    name: 'image',
  },
];

export const CONSTRAINT_List = [
  {
    id: 'n:n',
    name: 'N-N',
  },
  {
    id: 'n:1',
    name: 'N-1',
  },
  {
    id: '1:n',
    name: '1-N',
  },
  {
    id: '1:1',
    name: '1-1',
  },
];

export const CREDENTIAL_LIST: CredentialListItem[] = [
  {
    classification_name: 'OS',
    classification_id: 'os',
    list: [
      {
        model_id: 'host',
        model_name: 'Host',
        assoModelIds: [
          'host',
          'vmware_vm',
          'alibabacloud_ecs',
          'tencentcloud_cvm',
          'huaweicloud_ecs',
        ],
        attrs: [
          {
            attr_id: 'name',
            attr_name: 'Name',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'port',
            attr_name: 'Port',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'username',
            attr_name: 'Username',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'password',
            attr_name: 'Password',
            attr_type: 'pwd',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'remark',
            attr_name: 'Remark',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: false,
          },
        ],
      },
    ],
  },
  {
    classification_name: 'Database',
    classification_id: 'database',
    list: [
      {
        model_id: 'mysql',
        model_name: 'MySQL',
        assoModelIds: ['mysql'],
        attrs: [
          {
            attr_id: 'name',
            attr_name: 'Name',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'port',
            attr_name: 'Port',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'username',
            attr_name: 'Username',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'password',
            attr_name: 'Password',
            attr_type: 'pwd',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'remark',
            attr_name: 'Remark',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: false,
          },
        ],
      },
      {
        model_id: 'oracle',
        model_name: 'Oracle',
        assoModelIds: ['oracle'],
        attrs: [
          {
            attr_id: 'name',
            attr_name: 'Name',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'port',
            attr_name: 'Port',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'username',
            attr_name: 'Username',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'password',
            attr_name: 'Password',
            attr_type: 'pwd',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'remark',
            attr_name: 'Remark',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: false,
          },
        ],
      },
    ],
  },
  {
    classification_name: 'Device',
    classification_id: 'device',
    list: [
      {
        model_id: 'snmp',
        model_name: 'SNMP',
        assoModelIds: [
          'switch',
          'router',
          'loadbalance',
          'firewall',
          'hard_server',
          'storage',
          'security_equipment',
        ],
        attrs: [
          {
            attr_id: 'name',
            attr_name: 'Name',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'version',
            attr_name: 'SNMP Version',
            attr_type: 'enum',
            option: [
              {
                name: 'SNMP_V2',
                id: 0,
              },
              {
                name: 'SNMP_V2C',
                id: 1,
              },
              {
                name: 'SNMP_V3',
                id: 2,
              },
            ],
            editable: true,
            is_required: true,
            children: [
              {
                parent_id: 0,
                attr_id: 'port1',
                attr_name: 'Port',
                attr_type: 'str',
                option: [],
                editable: true,
                is_required: true,
              },
              {
                parent_id: 0,
                attr_id: 'community',
                attr_name: 'Community',
                attr_type: 'str',
                option: [],
                editable: true,
                is_required: true,
              },
              {
                parent_id: 1,
                attr_id: 'port1',
                attr_name: 'Port',
                attr_type: 'str',
                option: [],
                editable: true,
                is_required: true,
              },
              {
                parent_id: 1,
                attr_id: 'community',
                attr_name: 'Community',
                attr_type: 'str',
                option: [],
                editable: true,
                is_required: true,
              },
              {
                parent_id: 2,
                attr_id: 'port2',
                attr_name: 'Port',
                attr_type: 'str',
                option: [],
                editable: true,
                is_required: true,
              },
              {
                parent_id: 2,
                attr_id: 'username',
                attr_name: 'Username',
                attr_type: 'str',
                option: [],
                editable: true,
                is_required: true,
              },
              {
                parent_id: 2,
                attr_id: 'secret_key',
                attr_name: 'Secret Key',
                attr_type: 'pwd',
                option: [],
                editable: true,
                is_required: true,
              },
              {
                parent_id: 2,
                attr_id: 'hash_algorithm',
                attr_name: 'Hash Algorithm',
                attr_type: 'enum',
                option: [
                  {
                    name: 'MD5',
                    id: 0,
                  },
                  {
                    name: 'SHA-1',
                    id: 1,
                  },
                  {
                    name: 'SHA-224',
                    id: 2,
                  },
                  {
                    name: 'SHA-256',
                    id: 3,
                  },
                  {
                    name: 'SHA-384',
                    id: 4,
                  },
                  {
                    name: 'SHA-512',
                    id: 5,
                  },
                ],
                editable: true,
                is_required: true,
              },
              {
                parent_id: 2,
                attr_id: 'security_level',
                attr_name: 'Security Level',
                attr_type: 'enum',
                option: [
                  {
                    name: 'authNoPriv',
                    id: 0,
                  },
                  {
                    name: 'authPriv',
                    id: 1,
                  },
                ],
                editable: true,
                is_required: true,
                children: [
                  {
                    parent_id: 1,
                    attr_id: 'encryption_algorithm',
                    attr_name: 'Encryption Algorithm',
                    attr_type: 'enum',
                    option: [
                      {
                        name: 'AES-128',
                        id: 0,
                      },
                      {
                        name: 'AES-256',
                        id: 1,
                      },
                      {
                        name: 'DES',
                        id: 2,
                      },
                    ],
                    editable: true,
                    is_required: true,
                  },
                  {
                    parent_id: 1,
                    attr_id: 'encryption_key',
                    attr_name: 'Encryption Key',
                    attr_type: 'pwd',
                    option: [],
                    editable: true,
                    is_required: true,
                  },
                ],
              },
            ],
          },
          {
            attr_id: 'remark',
            attr_name: 'Remark',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: false,
          },
        ],
      },
    ],
  },
  {
    classification_name: 'Cloud',
    classification_id: 'cloud',
    list: [
      {
        model_id: 'alibabacloud',
        model_name: 'Alibaba Cloud',
        assoModelIds: ['tencentcloud_platform'],
        attrs: [
          {
            attr_id: 'name',
            attr_name: 'Name',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'access_key',
            attr_name: 'Access key',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'access_secret',
            attr_name: 'Access secret',
            attr_type: 'pwd',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'remarks',
            attr_name: 'Remarks',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: false,
          },
        ],
      },
      {
        model_id: 'tencentcloud',
        model_name: 'Tencent Cloud',
        assoModelIds: ['alibabacloud_platform'],
        attrs: [
          {
            attr_id: 'name',
            attr_name: 'Name',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'access_key',
            attr_name: 'Access key',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'access_secret',
            attr_name: 'Access secret',
            attr_type: 'pwd',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'remarks',
            attr_name: 'Remarks',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: false,
          },
        ],
      },
      {
        model_id: 'azure',
        model_name: 'Azure',
        assoModelIds: ['azure_platform'],
        attrs: [
          {
            attr_id: 'name',
            attr_name: 'Name',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'username',
            attr_name: 'Username',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'password',
            attr_name: 'Password',
            attr_type: 'pwd',
            option: [],
            editable: true,
            is_required: true,
          },
          {
            attr_id: 'remarks',
            attr_name: 'Remarks',
            attr_type: 'str',
            option: [],
            editable: true,
            is_required: false,
          },
        ],
      },
    ],
  },
];
