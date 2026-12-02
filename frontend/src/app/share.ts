/*
 * Handing something to the organizer outside the page: on the clipboard, or as a file.
 */

import { toast } from 'sonner';

import { organizerT } from './organizer-locales';

/** Copies `text`, and says whether that worked: `copied` when it did. */
export async function copyText(text: string, copied: string) {
  try {
    await navigator.clipboard.writeText(text);
    toast.success(copied);
  } catch {
    toast.error(organizerT('common.copyFailed'));
  }
}

/** Downloads `content` as a file named `name`. */
export function saveFile(content: Blob, name: string) {
  const url = URL.createObjectURL(content);
  const link = document.createElement('a');
  link.download = name;
  link.href = url;
  link.click();
  // The download has started by then.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
