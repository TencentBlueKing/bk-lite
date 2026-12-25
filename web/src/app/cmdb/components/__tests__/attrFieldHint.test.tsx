import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { IntlProvider } from 'react-intl';
import { afterEach, expect, it } from 'vitest';
import AttrFieldHint from '../attrFieldHint';
import { getAssetColumns } from '@/app/cmdb/utils/common';
import CustomTable from '@/components/custom-table';

const t = (key: string) => ({ string: '字符串', number: '数字', enumeration: '枚举' }[key] || key);

afterEach(cleanup);

it('表单悬停字段名时先显示类型，再显示用户提示', async () => {
  const user = userEvent.setup();
  render(
    <AttrFieldHint
      name="所属组织"
      attrType="organization"
      userPrompt={'实例所属的组织。\n填写组织全称'}
      showType
      t={(key) => (key === 'organization' ? '组织' : key)}
    />
  );

  await user.hover(screen.getByText('所属组织'));

  expect(await screen.findByText('组织')).toBeTruthy();
  expect(screen.getByText(/填写组织全称/)).toBeTruthy();
  expect(screen.getByText('所属组织').className).toContain('border-dotted');
});

it('表单没填用户提示时虚线仍在，悬停只显示类型', async () => {
  const user = userEvent.setup();
  render(<AttrFieldHint name="IP" attrType="str" userPrompt="   " showType t={t} />);

  await user.hover(screen.getByText('IP'));

  expect(await screen.findByText('字符串')).toBeTruthy();
  expect(screen.queryByText('字符串', { exact: false })).toBeTruthy();
  expect(screen.queryByText(/填写/)).toBeNull();
});

it('资产列表表头只显示说明，列名本身仍是字段名', async () => {
  const attrList = [
    {
      attr_id: 'inst_name',
      attr_name: '实例名',
      attr_type: 'str',
      is_required: true,
      editable: true,
      option: [],
      user_prompt: '用于区分不同实例的唯一名称',
    },
  ];

  const hinted = getAssetColumns({ attrList, t, fieldHintVariant: 'table' });
  expect(hinted[0].title).toBe('实例名');
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
  render(
    <IntlProvider locale="zh-CN" messages={{}}>
      <CustomTable columns={hinted as never[]} dataSource={[]} rowKey="inst_name" />
    </IntlProvider>
  );
  expect(screen.getByText('实例名').className).toContain('decoration-dotted');
  await userEvent.hover(screen.getByText('实例名'));
  expect(await screen.findByText('用于区分不同实例的唯一名称')).toBeTruthy();
  expect(screen.queryByText('字符串')).toBeNull();

  cleanup();
  const unnamed = getAssetColumns({
    attrList: [{ ...attrList[0], user_prompt: '   ' }],
    t,
    fieldHintVariant: 'table',
  });
  render(<>{unnamed[0].headerTitle}</>);
  expect(screen.getByText('实例名').className).not.toContain('decoration-dotted');
  expect(screen.getByText('实例名').className).not.toContain('border-dotted');

  cleanup();
  const plain = getAssetColumns({ attrList, t, showFieldHint: false });
  expect(plain[0].title).toBe('实例名');
  expect(plain[0].headerTitle).toBeUndefined();
});
