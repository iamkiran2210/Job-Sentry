import { toast as sonnerToast } from 'svelte-sonner';

export interface ToastAction {
  label: string;
  onClick: () => void;
}

/**
 * Recruiter-facing toast notifications powered by svelte-sonner.
 * Deduplicates accidental rapid double-fires within 1.5s while still popping fresh
 * notifications whenever the user re-runs an action.
 */
const recentToasts = new Map<string, number>();

function shouldEmit(kind: string, title: string, detail?: string): boolean {
  const key = `${kind}:${title}:${detail ?? ''}`;
  const now = Date.now();
  const prev = recentToasts.get(key) ?? 0;
  if (now - prev < 1500) return false;
  recentToasts.set(key, now);
  if (recentToasts.size > 60) {
    for (const [k, ts] of recentToasts) {
      if (now - ts > 10_000) recentToasts.delete(k);
    }
  }
  return true;
}

export const toast = {
  error: (title: string, detail?: string, opts?: { duration?: number; action?: ToastAction }) => {
    if (!shouldEmit('error', title, detail)) return;
    return sonnerToast.error(title, {
      description: detail,
      duration: opts?.duration ?? 8000,
      action: opts?.action
    });
  },
  warning: (title: string, detail?: string, opts?: { duration?: number; action?: ToastAction }) => {
    if (!shouldEmit('warning', title, detail)) return;
    return sonnerToast.warning(title, {
      description: detail,
      duration: opts?.duration ?? 6000,
      action: opts?.action
    });
  },
  success: (title: string, detail?: string, opts?: { duration?: number; action?: ToastAction }) => {
    if (!shouldEmit('success', title, detail)) return;
    return sonnerToast.success(title, {
      description: detail,
      duration: opts?.duration ?? 4500,
      action: opts?.action
    });
  },
  info: (title: string, detail?: string, opts?: { duration?: number; action?: ToastAction }) => {
    if (!shouldEmit('info', title, detail)) return;
    return sonnerToast.info(title, {
      description: detail,
      duration: opts?.duration ?? 3800,
      action: opts?.action
    });
  }
};
