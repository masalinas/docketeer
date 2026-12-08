import { MAX_FILE_SIZE_BYTES, MAX_FILES_PER_REQUEST, SUPPORTED_EXTENSIONS } from "../api/types";

function getExtension(filename: string): string {
  const dotIdx = filename.lastIndexOf(".");
  if (dotIdx <= 0 || dotIdx === filename.length - 1) {
    return "";
  }
  return filename.slice(dotIdx + 1).toLowerCase();
}

export function validateUploadFiles(files: File[]): string | null {
  if (files.length === 0) {
    return "Please select at least one file to upload.";
  }
  if (files.length > MAX_FILES_PER_REQUEST) {
    return `You can upload at most ${MAX_FILES_PER_REQUEST} files per batch (selected ${files.length}).`;
  }
  const allowed = new Set<string>(SUPPORTED_EXTENSIONS);
  for (const file of files) {
    const ext = getExtension(file.name);
    if (!allowed.has(ext)) {
      return `Unsupported file type for "${file.name}". Allowed: ${SUPPORTED_EXTENSIONS.join(", ")}.`;
    }
    if (file.size === 0) {
      return `File "${file.name}" is empty (0 bytes).`;
    }
    if (file.size > MAX_FILE_SIZE_BYTES) {
      return `File "${file.name}" exceeds the 50 MiB maximum size limit.`;
    }
  }
  return null;
}
