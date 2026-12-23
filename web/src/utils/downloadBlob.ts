export type BlobDownloadMode = 'detached' | 'remove' | 'removeChild' | 'setAttribute';

export function triggerBlobDownload(
  blob: Blob,
  filename: string | (() => string),
  mode: BlobDownloadMode,
): void {
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  const name = typeof filename === 'function' ? filename() : filename;
  if (mode === 'setAttribute') link.setAttribute('download', name);
  else link.download = name;
  if (mode !== 'detached') document.body.appendChild(link);
  link.click();
  if (mode === 'remove' || mode === 'setAttribute') link.remove();
  if (mode === 'removeChild') document.body.removeChild(link);
  URL.revokeObjectURL(objectUrl);
}

export function downloadBlobFile(blob: Blob, filename: string): void {
  const link = document.createElement('a');
  const objectUrl = URL.createObjectURL(blob);

  try {
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
  } finally {
    try {
      try {
        link.remove();
      } catch (removeError) {
        link.parentNode?.removeChild(link);
        throw removeError;
      }
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
  }
}
