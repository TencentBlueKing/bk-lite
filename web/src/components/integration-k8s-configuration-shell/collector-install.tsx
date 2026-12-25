import React, { useState } from 'react';
import { Alert, Button, message } from 'antd';
import { SearchOutlined, ToolOutlined } from '@ant-design/icons';
import CodeEditor from '@/components/code-editor';
import Icon from '@/components/icon';
import OperateDrawer from '@/components/operate-drawer';

type VerificationStatus = 'waiting' | 'success' | 'failed';

interface CommonIssue {
  id: number;
  title: string;
  reason: string;
  solutions: string[];
}

interface CollectorInstallViewProps {
  command: string;
  label: (key: string) => string;
  previous: string;
  reasonLabel: string;
  solutionLabel: string;
  onVerify: () => Promise<{ success?: boolean } | undefined>;
  onNext: () => void;
  successDelayMs: number;
  onPrev: () => void;
  issues: CommonIssue[];
}

const CollectorInstallView = ({
  command,
  label,
  previous,
  reasonLabel,
  solutionLabel,
  onVerify,
  onNext,
  successDelayMs,
  onPrev,
  issues,
}: CollectorInstallViewProps) => {
  const [isVerifying, setIsVerifying] = useState(false);
  const [verificationStatus, setVerificationStatus] = useState<VerificationStatus>('waiting');
  const [issuesOpen, setIssuesOpen] = useState(false);

  const handleVerify = async () => {
    try {
      setIsVerifying(true);
      const result = await onVerify();
      if (result?.success) {
        setVerificationStatus('success');
        setTimeout(() => onNext(), successDelayMs);
        return;
      }
      setVerificationStatus('failed');
      message.warning(label('verifyFailed'));
    } finally {
      setIsVerifying(false);
    }
  };

  const showIssues = () => setIssuesOpen(true);

  return (
    <div>
      <div className="mb-[20px]">
        <div className="flex items-center justify-between mb-[10px]">
          <div className="flex items-center">
            <Icon type="caijiqi" className="text-lg mr-2" />
            <h3 className="text-[14.5px] font-semibold">{label('installCollector')}</h3>
          </div>
          <Button icon={<ToolOutlined />} onClick={showIssues}>
            {label('commonIssues')}
          </Button>
        </div>
        <div className="bg-[var(--color-fill-1)] p-[10px] rounded-md">
          <p className="text-[var(--color-text-3)] text-[12px] mb-[6px]">
            {label('installCommandDesc')}
          </p>
          <CodeEditor
            mode="shell"
            theme="monokai"
            name="install-command"
            width="100%"
            height="120px"
            readOnly
            value={command}
            headerOptions={{ copy: true }}
          />
        </div>
      </div>
      <div className="mb-[10px]">
        <div className="flex items-center mb-3">
          <Icon type="renzhengyuanguanli" className="text-2xl mr-2" />
          <h3 className="text-[14.5px] font-semibold">{label('verifyStatus')}</h3>
        </div>
        <div className="flex items-center gap-4">
          <Button
            type="primary"
            loading={isVerifying}
            icon={<SearchOutlined />}
            onClick={handleVerify}
          >
            {label('verify')}
          </Button>
          <span className="text-[12px] text-[var(--color-text-3)]">
            {label('verifyWaitingDesc')}
          </span>
        </div>
      </div>
      {verificationStatus === 'success' && (
        <Alert
          message={<b className="text-[var(--color-success)]">{label('verifySuccess')}</b>}
          description={
            <div className="flex items-center text-[var(--color-success)]">
              <span className="font-medium">{label('verifySuccessDesc')}</span>
            </div>
          }
          type="success"
          showIcon
        />
      )}
      {verificationStatus === 'failed' && (
        <Alert
          message={<b className="text-[var(--color-warning)]">{label('verifyFailed')}</b>}
          description={
            <div className="flex items-center text-[var(--color-warning)]">
              <span className="font-medium">
                {label('verifyFailedDesc')}
                <Button type="link" className="p-[0]" onClick={showIssues}>
                  {label('commonIssues')}
                </Button>
                {label('troubleshoot')}
              </span>
            </div>
          }
          type="warning"
          showIcon
        />
      )}
      <div className="pt-[20px]">
        <Button onClick={onPrev}>← {previous}</Button>
      </div>
      <OperateDrawer
        title={label('commonIssues')}
        open={issuesOpen}
        onClose={() => setIssuesOpen(false)}
        width={600}
      >
        <div className="space-y-4">
          {issues.map((issue) => (
            <div key={issue.id} className="bg-[var(--color-fill-1)] p-4 rounded-lg">
              <div className="flex items-start mb-3">
                <div className="bg-[var(--color-primary)] text-white rounded-full w-6 h-6 flex items-center justify-center text-sm font-bold mr-3 flex-shrink-0">
                  {issue.id}
                </div>
                <div className="flex-1">
                  <h4 className="text-[14.5px] font-semibold mb-2">{issue.title}</h4>
                  <div className="text-sm text-[var(--color-text-3)] mb-3">
                    <span className="font-medium">{reasonLabel}</span>
                    {issue.reason}
                  </div>
                  <div className="text-sm">
                    <div className="font-medium text-[var(--color-text-2)] mb-2">
                      {solutionLabel}
                    </div>
                    <ul className="space-y-1 pl-4">
                      {issue.solutions.map((solution, index) => (
                        <li key={index} className="text-[var(--color-text-3)] flex items-start">
                          <span className="mr-2">•</span>
                          <span>{solution}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      </OperateDrawer>
    </div>
  );
};

export default CollectorInstallView;
