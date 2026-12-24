import assert from 'node:assert/strict';

import { getBindingPasswordCopy } from '../src/app/(core)/auth/signin/login-auth/bindingPasswordCopy';
import {
  isBindingPasswordSignin,
  isBindingSelectionLocked,
  resolveSigninSurface,
} from '../src/app/(core)/auth/signin/login-auth/orderedBindingState';

const builtinBinding = {
  id: 1,
  name: 'Platform Login',
  icon: 'user',
  description: 'Username and password',
  provider_key: 'bk_lite_builtin',
};

const adBinding = {
  id: 2,
  name: 'Corporate AD',
  icon: 'LDAP',
  description: 'Active Directory',
  provider_key: 'ad',
};

const ldapBinding = {
  id: 4,
  name: 'Generic LDAP',
  icon: 'LDAP',
  description: 'Generic LDAP',
  provider_key: 'ldap',
};

const feishuBinding = {
  id: 3,
  name: 'Feishu',
  icon: 'feishu',
  description: 'Feishu SSO',
  provider_key: 'feishu',
};

assert.equal(resolveSigninSurface('bindings-empty', null), 'builtin-password');
assert.equal(resolveSigninSurface('bindings-ready', builtinBinding), 'builtin-password');
assert.equal(resolveSigninSurface('bindings-ready', adBinding), 'binding-password');
assert.equal(resolveSigninSurface('bindings-ready', ldapBinding), 'binding-password');
assert.equal(resolveSigninSurface('bindings-ready', feishuBinding), 'binding-redirect');
assert.equal(isBindingPasswordSignin(adBinding), true);
assert.equal(isBindingPasswordSignin(ldapBinding), true);
assert.equal(isBindingPasswordSignin(feishuBinding), false);
assert.equal(
  isBindingSelectionLocked({ authStep: 'login', viewState: 'waiting' }),
  true,
);
assert.equal(
  isBindingSelectionLocked({ authStep: 'login', viewState: 'idle' }),
  false,
);

const t = (id: string, _defaultMessage?: string, values?: Record<string, string>) => {
  const bindingName = values?.bindingName || '';
  const messages: Record<string, string> = {
    'signin.loginAuth.bindingPassword.usernameLabel': `${bindingName} Username`,
    'signin.loginAuth.bindingPassword.usernamePlaceholder': `Enter your ${bindingName} username`,
    'signin.loginAuth.bindingPassword.passwordLabel': `${bindingName} Password`,
    'signin.loginAuth.bindingPassword.passwordPlaceholder': `Enter your ${bindingName} password`,
    'signin.loginAuth.bindingPassword.submitText': `Sign in with ${bindingName}`,
    'signin.loginAuth.bindingPassword.loadingText': `Signing in with ${bindingName}...`,
  };
  return messages[id] || id;
};

assert.deepEqual(getBindingPasswordCopy(adBinding, t), {
  usernameLabel: 'AD Username',
  usernamePlaceholder: 'Enter your AD username',
  passwordLabel: 'AD Password',
  passwordPlaceholder: 'Enter your AD password',
  submitText: 'Sign in with AD',
  loadingText: 'Signing in with AD...',
});

assert.deepEqual(getBindingPasswordCopy(ldapBinding, t), {
  usernameLabel: 'Generic LDAP Username',
  usernamePlaceholder: 'Enter your Generic LDAP username',
  passwordLabel: 'Generic LDAP Password',
  passwordPlaceholder: 'Enter your Generic LDAP password',
  submitText: 'Sign in with Generic LDAP',
  loadingText: 'Signing in with Generic LDAP...',
});

assert.deepEqual(getBindingPasswordCopy(feishuBinding, t), {
  usernameLabel: 'Feishu Username',
  usernamePlaceholder: 'Enter your Feishu username',
  passwordLabel: 'Feishu Password',
  passwordPlaceholder: 'Enter your Feishu password',
  submitText: 'Sign in with Feishu',
  loadingText: 'Signing in with Feishu...',
});

console.log('signin ad binding behavior tests passed');
