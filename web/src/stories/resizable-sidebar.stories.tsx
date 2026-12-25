import type { Meta, StoryObj } from '@storybook/nextjs';
import ResizableSidebar, { SidebarToolbar } from '@/components/resizable-sidebar';

const meta: Meta<typeof ResizableSidebar> = {
  title: 'Components/Layouts/ResizableSidebar',
  component: ResizableSidebar,
  args: {
    storageKey: 'storybook.resizableSidebar.width',
    collapseStorageKey: 'storybook.resizableSidebar.collapsed',
    defaultWidth: 240,
    minWidth: 180,
    maxWidth: 360,
  },
};

export default meta;

type Story = StoryObj<typeof ResizableSidebar>;

const Frame = ({ children }: { children: React.ReactNode }) => (
  <div className="flex h-[320px] gap-3 overflow-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-background-body)] p-3">
    {children}
    <div className="min-w-0 flex-1 rounded-lg bg-[var(--color-bg)] p-4 text-sm text-[var(--color-text-2)]">
      拖动分割线可调整宽度。收起后左侧完全隐藏，展开按钮浮在工作区左上角。
    </div>
  </div>
);

const TreePanel = () => (
  <div className="flex h-full min-h-0 flex-col gap-2 overflow-hidden bg-[var(--color-bg)] py-3 pl-3 text-sm text-[var(--color-text-2)]">
    <SidebarToolbar className="shrink-0">
      <input
        className="h-8 w-full rounded border border-[var(--color-border)] bg-[var(--color-bg)] px-2 text-sm text-[var(--color-text-1)]"
        placeholder="搜索对象"
        aria-label="搜索对象"
      />
    </SidebarToolbar>
    <div className="min-h-0 flex-1 overflow-y-auto pr-2">
      <div className="font-medium text-[var(--color-text-1)]">对象树</div>
      <div>计算 / Kubernetes</div>
      <div>数据库 / PostgreSQL</div>
    </div>
  </div>
);

export const Start: Story = {
  render: (args) => (
    <Frame>
      <ResizableSidebar {...args} placement="start">
        <TreePanel />
      </ResizableSidebar>
    </Frame>
  ),
};

export const End: Story = {
  render: (args) => (
    <Frame>
      <div className="min-w-0 flex-1 rounded-lg bg-[var(--color-bg)] p-4 text-sm text-[var(--color-text-2)]">
        右侧栏
      </div>
      <ResizableSidebar {...args} placement="end" storageKey="storybook.resizableSidebar.end.width">
        <TreePanel />
      </ResizableSidebar>
    </Frame>
  ),
};

export const NotCollapsible: Story = {
  args: {
    collapsible: false,
    storageKey: 'storybook.resizableSidebar.fixed.width',
  },
  render: (args) => (
    <Frame>
      <ResizableSidebar {...args}>
        <TreePanel />
      </ResizableSidebar>
    </Frame>
  ),
};
