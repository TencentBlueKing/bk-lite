import type { Meta, StoryObj } from '@storybook/nextjs';
import TopSection from '@/components/top-section';

const meta: Meta<typeof TopSection> = {
  title: 'Components/Layouts/TopSection',
  component: TopSection,
  args: {
    title: '组织架构',
    content: '维护组织与用户，并分配角色。说明最多两行，超出后省略。',
  },
};

export default meta;

type Story = StoryObj<typeof TopSection>;

export const Default: Story = {};

export const WithIcon: Story = {
  args: {
    iconType: 'tool',
  },
};

export const LongDescription: Story = {
  args: {
    content: '这是一段较长的说明，用来确认独立页眉高度随两行说明增长，不会被固定高度裁切，超出两行后省略。',
  },
};
