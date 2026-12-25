import React, { useEffect, useState } from 'react';
import KeywordSearch from '@/components/keyword-search';

interface TransferTreePanelProps {
  children: React.ReactNode;
  maxHeight?: number;
  onSearchChange: (value: string) => void;
  searchPlaceholder: string;
  searchValue: string;
}

const TransferTreePanel: React.FC<TransferTreePanelProps> = ({
  children,
  maxHeight = 250,
  onSearchChange,
  searchPlaceholder,
  searchValue,
}) => {
  const [searchDraft, setSearchDraft] = useState(searchValue);

  useEffect(() => {
    setSearchDraft(searchValue);
  }, [searchValue]);

  return (
    <div className="flex flex-col w-full">
      <div className="p-2">
        <KeywordSearch
          size="small"
          className="w-full"
          placeholder={searchPlaceholder}
          aria-label={searchPlaceholder}
          value={searchDraft}
          onChange={(event) => setSearchDraft(event.target.value)}
          onSearch={(value) => {
            setSearchDraft(value);
            onSearchChange(value);
          }}
          allowClear
        />
      </div>
      <div className="overflow-auto p-1" style={{ maxHeight }}>
        {children}
      </div>
    </div>
  );
};

export default TransferTreePanel;
