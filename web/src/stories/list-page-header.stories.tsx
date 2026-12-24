import type { Meta, StoryObj } from '@storybook/nextjs';
import { Button, Input } from 'antd';
import ListPageHeader from '@/components/list-page-header';

const meta: Meta<typeof ListPageHeader> = {
  title: 'Components/Layouts/ListPageHeader',
  component: ListPageHeader,
  args: {
    title: '知识库',
    description: '管理值班问答与变更说明。',
    filters: <Input placeholder="搜索" className="w-60" />,
    actions: <Button type="primary">新建</Button>,
  },
};

export default meta;

type Story = StoryObj<typeof ListPageHeader>;

export const Default: Story = {};

export const LongDescription: Story = {
  args: {
    description: '这是一段较长的说明，用来确认画布页眉说明最多两行，超出后省略，查询和操作仍靠右且不随说明长度左右漂移。',
  },
};
