/** 作业执行表单：阶段标题和选项、说明分成三层，避免字号混在一起。 */
export const executionStageFormClassName = [
  '[&_.ant-form-item]:mb-5',
  '[&_.ant-form-item-label]:!pb-1.5',
  '[&_.ant-form-item-label>label]:!text-base',
  '[&_.ant-form-item-label>label]:!font-semibold',
  '[&_.ant-form-item-label>label]:!leading-6',
  '[&_.ant-form-item-label>label]:!text-[var(--color-text-1)]',
  '[&_.ant-form-item-extra]:!mt-1',
  '[&_.ant-form-item-extra]:!text-xs',
  '[&_.ant-form-item-extra]:!leading-5',
  '[&_.ant-form-item-extra]:!text-[var(--color-text-3)]',
  '[&_.ant-radio-wrapper]:!text-sm',
  '[&_.ant-radio-wrapper]:!font-normal',
  '[&_.ant-radio-wrapper]:!text-[var(--color-text-2)]',
].join(' ');
