/**
 * Upload a File directly to a presigned S3/RustFS PUT URL using XMLHttpRequest.
 * Kept separate from @ist-os/contracts API calls without invoking raw fetch().
 */
export function uploadFileToPresignedUrl(
  uploadUrl: string,
  file: File,
  contentType: string
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", uploadUrl, true);
    xhr.setRequestHeader("Content-Type", contentType);
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve();
        return;
      }
      reject(new Error(`Presigned upload failed with HTTP ${xhr.status}`));
    };
    xhr.onerror = () => {
      reject(new Error("Network or CORS error during presigned document upload."));
    };
    xhr.send(file);
  });
}
