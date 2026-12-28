function triggerBlobDownloadWithAttachment(
  blob: Blob,
  filename: string | (() => string),
  attached: boolean,
): void {
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  const name = typeof filename === 'function' ? filename() : filename;
  link.download = name;
  if (attached) document.body.appendChild(link);
  link.click();
  if (attached) link.remove();
  URL.revokeObjectURL(objectUrl);
}

export function triggerBlobDownload(blob: Blob, filename: string | (() => string)): void {
  triggerBlobDownloadWithAttachment(blob, filename, true);
}

export function triggerDetachedBlobDownload(blob: Blob, filename: string | (() => string)): void {
  triggerBlobDownloadWithAttachment(blob, filename, false);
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
