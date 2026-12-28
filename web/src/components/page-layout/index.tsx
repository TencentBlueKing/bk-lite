import React from 'react';

interface CustomLayoutProps {
  topSection?: React.ReactNode;
  leftSection?: React.ReactNode;
  rightSection: React.ReactNode;
  height?: string;
}

const CustomLayout: React.FC<CustomLayoutProps> = ({ topSection, leftSection, rightSection, height }) => {
  return (
    <div className="w-full">
      {topSection && <div>{topSection}</div>}

      <div
        className={`flex w-full min-w-0 overflow-hidden rounded-lg bg-[var(--color-bg)] ${topSection ? 'mt-3' : ''}`}
        style={{
          height: height || (topSection ? 'calc(100vh - 181px)' : 'calc(100vh - 105px)'),
        }}
      >
        {leftSection && (
          <div
            className="flex w-[230px] flex-shrink-0 flex-col items-center justify-items-center border-r border-[var(--color-border)] bg-[var(--color-bg)] p-3 pt-4"
          >
            {leftSection}
          </div>
        )}
        <div
          className="h-full min-w-0 flex-1 overflow-x-auto overflow-y-hidden bg-[var(--color-bg)] p-4"
        >
          {rightSection}
        </div>
      </div>
    </div>
  );
};

export default CustomLayout;
