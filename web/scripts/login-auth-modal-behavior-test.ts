import assert from 'node:assert/strict';

import {
  buildLoginAuthBindingPayload,
  getLoginAuthUnavailableEditingInstance,
  getLoginAuthInstanceNotFoundContent,
  resolveLoginAuthDefaultExternalField,
  resolveLoginAuthProviderKey,
  resolveLoginAuthTemplate,
  allowsEmptyLoginAuthDefaultGroup,
  isLoginAuthDefaultGroupLocked,
  shouldShowLoginAuthUnmatchedUserAction,
} from '../src/app/system-manager/utils/loginAuthFormUtils';

assert.equal(
  getLoginAuthInstanceNotFoundContent({
    loading: true,
    hasAvailableInstances: false,
    loadingText: '加载中',
    emptyText: '暂无可用的登录认证集成实例',
  }),
  '加载中',
);
assert.equal(
  getLoginAuthInstanceNotFoundContent({
    loading: false,
    hasAvailableInstances: false,
    loadingText: '加载中',
    emptyText: '暂无可用的登录认证集成实例',
  }),
  '暂无可用的登录认证集成实例',
);
assert.equal(
  getLoginAuthInstanceNotFoundContent({
    loading: false,
    hasAvailableInstances: true,
    loadingText: '加载中',
    emptyText: '暂无可用的登录认证集成实例',
  }),
  undefined,
);

assert.equal(shouldShowLoginAuthUnmatchedUserAction('wechat'), true);
assert.equal(shouldShowLoginAuthUnmatchedUserAction('feishu'), true);
assert.equal(shouldShowLoginAuthUnmatchedUserAction('wecom'), true);
assert.equal(shouldShowLoginAuthUnmatchedUserAction('blueking'), true);
assert.equal(shouldShowLoginAuthUnmatchedUserAction('ad'), true);
assert.equal(shouldShowLoginAuthUnmatchedUserAction('bk_lite_builtin'), false);
assert.equal(allowsEmptyLoginAuthDefaultGroup('wechat'), true);
assert.equal(allowsEmptyLoginAuthDefaultGroup('ad'), true);
assert.equal(allowsEmptyLoginAuthDefaultGroup('bk_lite_builtin'), false);
assert.equal(isLoginAuthDefaultGroupLocked('wechat'), true);
assert.equal(isLoginAuthDefaultGroupLocked('feishu'), false);
assert.equal(isLoginAuthDefaultGroupLocked('wecom'), false);
assert.equal(isLoginAuthDefaultGroupLocked('blueking'), false);
assert.equal(isLoginAuthDefaultGroupLocked('ad'), false);
assert.equal(
  resolveLoginAuthProviderKey(12, [{ id: 12, name: 'WeChat', provider_key: 'wechat', provider_name: 'WeChat' }], {
    id: 1,
    name: 'old',
    integration_instance: 11,
    integration_instance_name: 'Feishu',
    provider_key: 'feishu',
    icon: '',
    description: '',
    order: 1,
    enabled: true,
    external_field: '',
    platform_field: 'email',
    unmatched_user_action: 'deny',
    default_group_name: '',
  }),
  'wechat'
);
assert.deepEqual(
  getLoginAuthUnavailableEditingInstance(
    [{ id: 12, name: 'WeChat', provider_key: 'wechat', provider_name: 'WeChat' }],
    {
      id: 1,
      name: 'Feishu Login',
      integration_instance: 2,
      integration_instance_name: 'Feishu SSO',
      provider_key: 'feishu',
      icon: '',
      description: '',
      order: 1,
      enabled: true,
      external_field: '',
      platform_field: 'email',
      unmatched_user_action: 'deny',
      default_group_name: '',
      dependency_status: { available: false, reason: 'capability_not_ready' },
    },
  ),
  { id: 2, name: 'Feishu SSO', provider_key: 'feishu', provider_name: '' },
);
assert.equal(
  getLoginAuthUnavailableEditingInstance(
    [{ id: 2, name: 'Feishu SSO', provider_key: 'feishu', provider_name: 'Feishu' }],
    {
      id: 1,
      name: 'Feishu Login',
      integration_instance: 2,
      integration_instance_name: 'Feishu SSO',
      provider_key: 'feishu',
      icon: '',
      description: '',
      order: 1,
      enabled: true,
      external_field: '',
      platform_field: 'email',
      unmatched_user_action: 'deny',
      default_group_name: '',
      dependency_status: { available: true, reason: '' },
    },
  ),
  null,
);
assert.equal(
  resolveLoginAuthDefaultExternalField({
    title: 'Login Auth',
    groups: [],
    available_external_fields: ['user_id', 'open_id'],
    matchable_fields: [],
    receivable_fields: [],
    default_external_match_field: 'user_id',
    default_external_receive_field: '',
  }),
  'user_id'
);
assert.equal(
  resolveLoginAuthDefaultExternalField({
    title: 'Login Auth',
    groups: [],
    available_external_fields: ['open_id', 'unionid'],
    matchable_fields: [],
    receivable_fields: [],
    default_external_match_field: '',
    default_external_receive_field: '',
  }),
  'open_id'
);
assert.equal(resolveLoginAuthDefaultExternalField(null), '');
assert.deepEqual(
  resolveLoginAuthTemplate(
    18,
    [{ id: 18, name: 'Feishu SSO', provider_key: 'feishu', provider_name: 'Feishu' }],
    [{
      key: 'feishu',
      name: 'Feishu',
      description: '',
      instance_template: [],
      instance_templates: {},
      business_templates: {
        login_auth_form: {
          title: 'Login Auth',
          groups: [],
          available_external_fields: ['user_id', 'open_id'],
          matchable_fields: [],
          receivable_fields: [],
          default_external_match_field: 'user_id',
          default_external_receive_field: '',
        },
      },
      capabilities: [{
        key: 'login_auth',
        name: 'Login Auth',
        description: '',
        connection_template: [],
        business_template: 'login_auth_form',
      }],
    }],
  ),
  {
    title: 'Login Auth',
    groups: [],
    available_external_fields: ['user_id', 'open_id'],
    matchable_fields: [],
    receivable_fields: [],
    default_external_match_field: 'user_id',
    default_external_receive_field: '',
  }
);

assert.deepEqual(
  buildLoginAuthBindingPayload(
    {
      name: '  微信登录  ',
      integration_instance: 12,
      enabled: true,
      icon: 'wechat',
      description: '  desc  ',
      external_field: ' openid ',
      platform_field: 'email',
      unmatched_user_action: 'create',
      default_group_id: 9,
      order: 99,
    },
    'wechat',
  ),
  {
    name: '微信登录',
    integration_instance: 12,
    icon: 'wechat',
    description: '  desc  ',
    external_field: 'openid',
    platform_field: 'email',
    unmatched_user_action: 'create',
    default_group_id: null,
  }
);

assert.deepEqual(
  buildLoginAuthBindingPayload(
    {
      name: '  飞书登录  ',
      integration_instance: 18,
      enabled: true,
      icon: '',
      description: '  desc  ',
      external_field: ' user_id ',
      platform_field: 'username',
      unmatched_user_action: 'create',
      default_group_id: 4,
      order: 7,
    },
    'feishu',
  ),
  {
    name: '飞书登录',
    integration_instance: 18,
    icon: '',
    description: '  desc  ',
    external_field: 'user_id',
    platform_field: 'username',
    unmatched_user_action: 'create',
    default_group_id: 4,
  }
);

assert.deepEqual(
  buildLoginAuthBindingPayload(
    {
      name: '内置登录',
      integration_instance: 1,
      icon: '',
      description: '',
      external_field: 'username',
      platform_field: 'username',
      unmatched_user_action: 'create',
      default_group_id: 4,
    },
    'bk_lite_builtin',
  ),
  {
    name: '内置登录',
    integration_instance: 1,
    icon: '',
    description: '',
    external_field: 'username',
    platform_field: 'username',
    unmatched_user_action: 'deny',
    default_group_id: null,
  }
);

// WeChat manifest 现在默认外部字段为 openid(无下划线)
assert.equal(
  resolveLoginAuthDefaultExternalField({
    title: 'Login Auth',
    groups: [],
    available_external_fields: ['openid', 'unionid'],
    matchable_fields: [],
    receivable_fields: [],
    default_external_match_field: 'openid',
    default_external_receive_field: '',
  }),
  'openid'
);

console.log('login-auth modal behavior validation passed');
