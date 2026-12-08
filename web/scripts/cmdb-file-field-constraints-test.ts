import * as assert from 'node:assert/strict';
import * as constraintsModule from '../src/app/cmdb/utils/fileFieldConstraints';

assert.equal(
  typeof constraintsModule?.isFileFieldType,
  'function',
  'expected shared file field constraint helper to exist'
);
assert.equal(
  typeof constraintsModule?.getFileFieldConstraintMeta,
  'function',
  'expected shared file field constraint metadata lookup to exist'
);

const { isFileFieldType, getFileFieldConstraintMeta } = constraintsModule as {
  isFileFieldType: (value: string) => boolean;
  getFileFieldConstraintMeta: (value: 'attachment' | 'image') => {
    maxCount: number;
    maxSizeMB: number;
    supportedTypeKey: string;
    behavior: {
      supportsRequired: boolean;
      supportsUnique: boolean;
      supportsSearch: boolean;
      supportsFilter: boolean;
      supportsSort: boolean;
      supportsExcelImportExport: boolean;
      supportsAutoAssociation: boolean;
    };
  };
};

assert.equal(isFileFieldType('attachment'), true);
assert.equal(isFileFieldType('image'), true);
assert.equal(isFileFieldType('str'), false);

assert.deepEqual(getFileFieldConstraintMeta('attachment'), {
  maxCount: 5,
  maxSizeMB: 50,
  accept:
    '.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.csv,.md,.rtf,.zip,.rar,.7z,.gz,.tar,.jpg,.jpeg,.png,.gif,.webp,.bmp',
  supportedTypeKey: 'Model.fileFieldSupportedAttachmentTypes',
  behavior: {
    supportsRequired: false,
    supportsUnique: false,
    supportsSearch: false,
    supportsFilter: false,
    supportsSort: false,
    supportsExcelImportExport: false,
    supportsAutoAssociation: false,
  },
});

assert.deepEqual(getFileFieldConstraintMeta('image'), {
  maxCount: 5,
  maxSizeMB: 10,
  accept: '.jpg,.jpeg,.png,.gif,.webp,.bmp',
  supportedTypeKey: 'Model.fileFieldSupportedImageTypes',
  behavior: {
    supportsRequired: false,
    supportsUnique: false,
    supportsSearch: false,
    supportsFilter: false,
    supportsSort: false,
    supportsExcelImportExport: false,
    supportsAutoAssociation: false,
  },
});

console.log('cmdb file field constraints test passed');
