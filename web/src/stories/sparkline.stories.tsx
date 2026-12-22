import type { Meta, StoryObj } from '@storybook/nextjs';

import Sparkline from '@/components/sparkline';

const meta = {
  title: 'Framework/Charts/TimeSeries/Sparkline',
  component: Sparkline,
  args: { data: [1, 3, 2, 4, 3, 6, 5] },
  render: (args) => <Sparkline {...args} />,
} satisfies Meta<typeof Sparkline>;

export default meta;
type Story = StoryObj<typeof meta>;

export const LineWithGaps: Story = { args: { data: [1, 3, null, 2, null, 4, 3] } };
export const Area: Story = { args: { kind: 'area' } };
export const FixedWidth: Story = {
  args: { kind: 'area', width: 56, height: 14, fit: 'fixed', color: 'var(--color-text-3)' },
};
