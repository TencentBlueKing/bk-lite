export const MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024;

export function saveDownload(file: Blob, filename: string) {
  const url = URL.createObjectURL(file);
  try {
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
