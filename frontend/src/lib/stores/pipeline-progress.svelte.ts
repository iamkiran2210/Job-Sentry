import { goto } from '$app/navigation';
import { toast } from './toast.svelte';
import { networkStatus } from './network.svelte';
import { ApiError, isPageUnloading } from '$lib/services/api-client';
import { resumeStatus } from '$lib/services/resumes';
import {
  getRankingHistory,
  notifyCandidate,
  notifyJobCandidates,
  runRanking,
  verifyApplication,
  type RunOptions
} from '$lib/services/applications';

export type PipelineStage =
  | 'uploading'
  | 'analyzing'
  | 'verifying'
  | 'ranking'
  | 'notifying'
  | 'waiting_connection'
  | 'completed'
  | 'failed';

export type PipelineKind =
  | 'upload_and_rank'
  | 'rank'
  | 'rescore'
  | 'selected'
  | 'individual'
  | 'verify'
  | 'notify';

export type RetryPayload =
  | { type: 'rank'; jobId: string; options?: RunOptions }
  | { type: 'verify'; applicationId: string }
  | {
      type: 'notify';
      applicationId: string;
      payload?: { outcome?: 'shortlisted' | 'rejected'; feedback?: string; include_score?: boolean };
    }
  | {
      type: 'notify_job';
      jobId: string;
      applicationIds?: string[];
    };

export interface PipelineJobTask {
  id: string;
  jobId: string;
  jobName: string;
  kind: PipelineKind;
  stage: PipelineStage;
  progress: number;
  detail: string;
  subject?: string;
  includeNotify?: boolean;
  autoRank?: boolean;
  resumeIds?: string[];
  completedResumeIds?: string[];
  failedResumeIds?: string[];
  totalFiles?: number;
  doneFiles?: number;
  verifiedCount?: number;
  runCountBefore?: number;
  retryPayload?: RetryPayload;
  startedAt: number;
  updatedAt: number;
  finishedAt?: number;
}

const STORAGE_KEY = 'js_pipeline_tasks_v1';
const ACTIVE_TTL_MS = 20 * 60 * 1000;
const FINISHED_TTL_MS = 90 * 1000;

const STAGE_LABEL: Record<PipelineStage, string> = {
  uploading: 'Uploading',
  analyzing: 'Analyzing',
  verifying: 'Verifying',
  ranking: 'Ranking',
  notifying: 'Notifying',
  waiting_connection: 'Waiting for connection',
  completed: 'Completed',
  failed: 'Failed'
};

export const KIND_LABEL: Record<PipelineKind, string> = {
  upload_and_rank: 'Upload & Rank',
  rank: 'Ranking',
  rescore: 'Re-run all',
  selected: 'Selected re-run',
  individual: 'Individual rank',
  verify: 'Verification',
  notify: 'Notification'
};

function canUseStorage(): boolean {
  try {
    return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined';
  } catch {
    return false;
  }
}

export function isNetworkIssue(err: unknown): boolean {
  if (err instanceof ApiError) {
    return !err.isPageUnload && (err.isNetworkError || err.status === 0);
  }
  return typeof navigator !== 'undefined' && !navigator.onLine;
}

class PipelineProgressStore {
  tasks = $state<PipelineJobTask[]>([]);
  /** Reactive counter bumped whenever a job finishes so open pages (e.g. Ranking) auto-refresh. */
  lastCompleted = $state<{ jobId: string; kind: PipelineKind; at: number } | null>(null);

  private timers = new Map<string, ReturnType<typeof setInterval>>();
  private dismissTimers = new Map<string, ReturnType<typeof setTimeout>>();
  private retryingIds = new Set<string>();
  private hydrated = false;
  private reconnectBound = false;

  private persist() {
    if (!canUseStorage()) return;
    try {
      if (this.tasks.length === 0) {
        window.localStorage.removeItem(STORAGE_KEY);
      } else {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(this.tasks));
      }
    } catch {
      /* ignore quota/private mode errors */
    }
  }

  private clearTimers(id: string) {
    const t = this.timers.get(id);
    if (t) {
      clearInterval(t);
      this.timers.delete(id);
    }
    const d = this.dismissTimers.get(id);
    if (d) {
      clearTimeout(d);
      this.dismissTimers.delete(id);
    }
  }

  private bindReconnect() {
    if (this.reconnectBound) return;
    this.reconnectBound = true;
    networkStatus.init();
    networkStatus.onReconnect(() => {
      this.handleConnectionRestored();
    });
  }

  /** Automatically resumes paused/waiting tasks as soon as internet connectivity is restored. */
  handleConnectionRestored() {
    for (const task of [...this.tasks]) {
      if (task.stage === 'completed' || task.stage === 'failed') continue;
      if (task.stage === 'waiting_connection') {
        const hasPendingResumes =
          !!task.resumeIds?.length &&
          (task.completedResumeIds?.length ?? 0) + (task.failedResumeIds?.length ?? 0) <
            Math.max(task.totalFiles ?? task.resumeIds.length, task.resumeIds.length);
        if (hasPendingResumes) {
          task.stage = 'analyzing';
          task.detail = 'Back online — resuming resume analysis tracking…';
          task.updatedAt = Date.now();
          this.persist();
          this.startResumePolling(task.id);
        } else if (task.retryPayload) {
          void this.retryTask(task.id, { checkServerFirst: true });
        } else {
          task.stage = 'ranking';
          task.detail = 'Back online — checking latest ranking status…';
          task.updatedAt = Date.now();
          this.persist();
          this.reconcileInFlightRanking(task.id);
        }
      }
    }
  }

  /**
   * Restores active/recent pipeline tasks from localStorage after a full page refresh
   * and seamlessly resumes polling backend resume/ranking status.
   */
  hydrateAndResume() {
    this.bindReconnect();
    if (this.hydrated || !canUseStorage()) return;
    this.hydrated = true;

    let saved: PipelineJobTask[] = [];
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) saved = parsed as PipelineJobTask[];
    } catch {
      return;
    }

    const now = Date.now();
    const valid = saved.filter((t) => {
      if (!t?.id || !t?.jobId) return false;
      const age = now - (t.finishedAt ?? t.updatedAt ?? t.startedAt ?? 0);
      if (t.stage === 'completed' || t.stage === 'failed') return age < FINISHED_TTL_MS;
      return age < ACTIVE_TTL_MS;
    });

    this.tasks = valid;
    this.persist();

    for (const task of valid) {
      if (task.stage === 'completed' || task.stage === 'failed') {
        const remaining = Math.max(2500, 8000 - (now - (task.finishedAt ?? now)));
        const dt = setTimeout(() => this.dismiss(task.id), remaining);
        this.dismissTimers.set(task.id, dt);
        continue;
      }

      if (task.stage === 'waiting_connection') {
        if (networkStatus.isConnected) {
          void this.retryTask(task.id, { checkServerFirst: true });
        }
        continue;
      }

      // Case 1: Resumes were already uploaded and Celery is analyzing them -> resume global polling!
      if (task.resumeIds && task.resumeIds.length > 0 && (task.stage === 'uploading' || task.stage === 'analyzing')) {
        task.stage = 'analyzing';
        task.detail = 'Resumed tracking resume analysis after refresh…';
        this.persist();
        this.startResumePolling(task.id);
        continue;
      }

      // Case 2: Page refreshed during active file upload before any resumeId returned
      if (task.stage === 'uploading' && (!task.resumeIds || task.resumeIds.length === 0)) {
        this.fail(
          task.id,
          'Upload was interrupted by page refresh before finishing. Please re-upload any unfinished files.',
          `${task.jobName} · Upload interrupted`
        );
        continue;
      }

      // Case 3: Page refreshed while ranking/verification/notification (or ranking's initial 'analyzing'
      // phase without resumeIds) was running on backend -> smoothly reconnect & reconcile!
      if (
        task.stage === 'analyzing' ||
        task.stage === 'verifying' ||
        task.stage === 'ranking' ||
        task.stage === 'notifying'
      ) {
        task.detail = 'Reconnecting to in-progress run after refresh…';
        this.persist();
        this.reconcileInFlightRanking(task.id);
      }
    }
  }

  /** Starts (or replaces) a live pipeline task for a specific job. */
  start(opts: {
    jobId: string;
    jobName: string;
    kind: PipelineKind;
    stage: PipelineStage;
    detail: string;
    progress?: number;
    subject?: string;
    includeNotify?: boolean;
    autoRank?: boolean;
    totalFiles?: number;
    runCountBefore?: number;
    retryPayload?: RetryPayload;
    notify?: boolean;
  }): string {
    this.bindReconnect();
    for (const existing of this.tasks) {
      if (existing.jobId === opts.jobId) {
        this.clearTimers(existing.id);
      }
    }

    const now = Date.now();
    const id = `${opts.jobId}-${now}-${Math.random().toString(36).slice(2, 6)}`;
    const task: PipelineJobTask = {
      id,
      jobId: opts.jobId,
      jobName: opts.jobName.trim() || 'Job',
      kind: opts.kind,
      stage: opts.stage,
      progress: opts.progress ?? 12,
      detail: opts.detail,
      subject: opts.subject,
      includeNotify: opts.includeNotify,
      autoRank: opts.autoRank,
      resumeIds: [],
      completedResumeIds: [],
      failedResumeIds: [],
      totalFiles: opts.totalFiles,
      doneFiles: 0,
      runCountBefore: opts.runCountBefore,
      retryPayload: opts.retryPayload,
      startedAt: now,
      updatedAt: now
    };
    this.tasks = [task, ...this.tasks.filter((x) => x.jobId !== opts.jobId)];
    this.persist();

    if (opts.notify) {
      toast.info(`${task.jobName} · ${STAGE_LABEL[task.stage]}`, task.detail, { duration: 3000 });
    }
    return id;
  }

  /** Pauses a task cleanly on internet/server outage so it auto-resumes & re-runs once back online. */
  pauseForConnection(id: string, detail?: string) {
    if (isPageUnloading()) return;
    this.clearTimers(id);
    const task = this.tasks.find((t) => t.id === id);
    if (!task || task.stage === 'completed') return;
    task.stage = 'waiting_connection';
    task.detail =
      detail ??
      (task.retryPayload
        ? 'Connection lost — will automatically reconnect and re-run once back online.'
        : 'Connection lost — waiting for internet to resume tracking.');
    task.updatedAt = Date.now();
    this.persist();
    networkStatus.markUnreachable();
  }

  /**
   * Re-runs or resumes a paused/failed task (triggered automatically when internet returns
   * OR manually when the user clicks "Retry now" on the progress bar).
   */
  async retryTask(id: string, opts: { checkServerFirst?: boolean } = {}) {
    if (this.retryingIds.has(id)) return;
    const task = this.tasks.find((t) => t.id === id);
    if (!task || task.stage === 'completed') return;

    if (!networkStatus.isConnected) {
      const ok = await networkStatus.checkNow(false);
      if (!ok) return;
    }

    const hasPendingResumes =
      !!task.resumeIds?.length &&
      (task.completedResumeIds?.length ?? 0) + (task.failedResumeIds?.length ?? 0) <
        Math.max(task.totalFiles ?? task.resumeIds.length, task.resumeIds.length);
    if (hasPendingResumes) {
      task.stage = 'analyzing';
      task.detail = 'Resuming resume analysis tracking…';
      task.updatedAt = Date.now();
      this.persist();
      this.startResumePolling(id);
      return;
    }

    const payload = task.retryPayload;
    if (!payload) {
      task.stage = 'ranking';
      task.detail = 'Checking latest server status…';
      task.updatedAt = Date.now();
      this.persist();
      this.reconcileInFlightRanking(id);
      return;
    }

    this.retryingIds.add(id);
    try {
      if (payload.type === 'rank') {
        // Before issuing a fresh POST /rank after reconnect, check if the server already completed it!
        if (opts.checkServerFirst) {
          try {
            const hist = await getRankingHistory(task.jobId);
            const latest = hist[0];
            const latestTs = latest?.created_at ?? latest?.executed_at;
            const latestMs = latestTs ? Date.parse(latestTs) : 0;
            const countIncreased =
              typeof task.runCountBefore === 'number' && hist.length > task.runCountBefore;
            const newerTimestamp = latestMs > 0 && latestMs >= task.startedAt - 2000;
            if (countIncreased || newerTimestamp) {
              this.complete(id, 'Ranking completed while reconnecting — scores are up to date.', {
                title: `Ranking complete · ${task.jobName}`
              });
              return;
            }
          } catch (checkErr) {
            if (isPageUnloading()) return;
            if (isNetworkIssue(checkErr)) {
              this.pauseForConnection(id);
              return;
            }
          }
        }

        const runOpts = payload.options ?? {};
        task.stage = 'verifying';
        task.progress = Math.max(task.progress, 32);
        task.detail = 'Reconnected — running ranking now…';
        task.updatedAt = Date.now();
        this.persist();
        this.simulateRankingPhases(id, {
          includesVerify: runOpts.forceVerify || !runOpts.force,
          includeNotify: !!runOpts.autoApplyDecisions,
          isRerun: !!runOpts.force,
          subject: task.subject
        });

        try {
          const res = await runRanking(payload.jobId, runOpts);
          const verifiedCount = typeof res?.verified_count === 'number' ? res.verified_count : 0;
          const autoApplied = typeof res?.auto_applied_count === 'number' ? res.auto_applied_count : 0;
          const notifSent = typeof res?.notifications_sent === 'number' ? res.notifications_sent : 0;
          const notifFailed = typeof res?.notifications_failed === 'number' ? res.notifications_failed : 0;
          const notifResults = Array.isArray(res?.notification_results)
            ? (res.notification_results as { channel?: string; reason?: string }[])
            : [];
          if (verifiedCount > 0) {
            toast.info(
              `${task.jobName} · Verified`,
              `Completed verification checks for ${verifiedCount} applicant${verifiedCount === 1 ? '' : 's'}.`
            );
          }
          if (notifFailed > 0) {
            const firstErr =
              notifResults.find((n) => n.channel === 'sendpulse_failed' || n.channel === 'smtp_failed')
                ?.reason ?? 'Check SendPulse settings in backend/.env.';
            this.fail(
              id,
              `Auto-applied ${autoApplied} decision(s), but ${notifFailed} email(s) failed: ${firstErr}`,
              `${task.jobName} · Email notification issue`
            );
            return;
          }
          const parts = ['Ranking completed after reconnection.'];
          if (verifiedCount > 0) parts.push(`Verified ${verifiedCount} applicant(s).`);
          if (notifSent > 0) parts.push(`Emailed ${notifSent} candidate(s).`);
          this.complete(id, parts.join(' '), {
            title: `Ranking complete · ${task.jobName}`,
            verifiedCount
          });
        } catch (err) {
          if (isPageUnloading()) return;
          if (isNetworkIssue(err)) {
            this.pauseForConnection(id);
            return;
          }
          const msg = err instanceof ApiError ? err.message : 'Ranking failed';
          this.fail(id, msg, `${task.jobName} · Ranking failed`);
        }
      } else if (payload.type === 'verify') {
        this.transition(id, 'verifying', `Reconnected — verifying ${task.subject ?? 'applicant'}…`, 45);
        try {
          await verifyApplication(payload.applicationId);
          this.complete(id, `Verification checks completed for ${task.subject ?? 'applicant'}.`, {
            title: `Verified · ${task.jobName}`,
            verifiedCount: 1
          });
        } catch (err) {
          if (isPageUnloading()) return;
          if (isNetworkIssue(err)) {
            this.pauseForConnection(id);
            return;
          }
          this.fail(
            id,
            err instanceof ApiError ? err.message : 'Verification failed',
            `${task.jobName} · Verification failed`
          );
        }
      } else if (payload.type === 'notify_job') {
        this.transition(id, 'notifying', 'Reconnected — sending shortlisted & rejected status emails…', 55);
        try {
          const res = await notifyJobCandidates(payload.jobId, {
            application_ids: payload.applicationIds,
            statuses: ['shortlisted', 'rejected']
          });
          if (res.total_targeted === 0) {
            this.complete(id, 'No shortlisted or rejected candidates found to notify.', {
              title: `Notifications · ${task.jobName}`
            });
          } else if (res.notifications_failed > 0) {
            const firstErr =
              res.notification_results.find(
                (n) => n.channel === 'sendpulse_failed' || n.channel === 'smtp_failed'
              )?.reason ?? 'Check SendPulse settings.';
            this.fail(
              id,
              `Sent ${res.notifications_sent} of ${res.total_targeted} email(s); ${res.notifications_failed} failed: ${firstErr}`,
              `${task.jobName} · Email notification issue`
            );
          } else {
            const parts = [
              `Sent ${res.notifications_sent} status email${res.notifications_sent === 1 ? '' : 's'} (${res.shortlisted_targeted} shortlisted, ${res.rejected_targeted} rejected).`
            ];
            if (res.notifications_skipped > 0) {
              parts.push(`${res.notifications_skipped} skipped (missing or invalid email).`);
            }
            this.complete(id, parts.join(' '), {
              title: `Notifications sent · ${task.jobName}`
            });
          }
        } catch (err) {
          if (isPageUnloading()) return;
          if (isNetworkIssue(err)) {
            this.pauseForConnection(id);
            return;
          }
          this.fail(
            id,
            err instanceof ApiError ? err.message : 'Could not notify candidates',
            `${task.jobName} · Notification failed`
          );
        }
      } else if (payload.type === 'notify') {
        this.transition(id, 'notifying', `Reconnected — sending email to ${task.subject ?? 'candidate'}…`, 55);
        try {
          const res = await notifyCandidate(payload.applicationId, payload.payload);
          if (res.delivered) {
            this.complete(
              id,
              `Email delivered to ${res.recipient ?? task.subject ?? 'candidate'} (${res.subject}).`,
              { title: `Notification sent · ${task.jobName}` }
            );
          } else if (
            res.channel === 'sendpulse_failed' ||
            res.channel === 'smtp_failed' ||
            res.channel === 'skipped'
          ) {
            this.fail(id, res.reason, `${task.jobName} · Candidate email not sent`);
          } else {
            this.complete(id, `Recorded in Audit Outbox (${res.subject}) — ${res.reason}`, {
              title: `Notification logged · ${task.jobName}`
            });
          }
        } catch (err) {
          if (isPageUnloading()) return;
          if (isNetworkIssue(err)) {
            this.pauseForConnection(id);
            return;
          }
          this.fail(
            id,
            err instanceof ApiError ? err.message : 'Could not notify candidate',
            `${task.jobName} · Notification failed`
          );
        }
      }
    } finally {
      this.retryingIds.delete(id);
    }
  }

  /** Attaches an uploaded resume ID to an active task and ensures background polling survives refresh/navigation. */
  attachUploadedResume(
    id: string,
    resumeId: string,
    opts: { fileName?: string; totalFiles?: number; autoRank?: boolean } = {}
  ) {
    const task = this.tasks.find((t) => t.id === id);
    if (!task) return;
    const list = task.resumeIds ?? [];
    if (!list.includes(resumeId)) {
      task.resumeIds = [...list, resumeId];
    }
    if (typeof opts.totalFiles === 'number') task.totalFiles = opts.totalFiles;
    if (typeof opts.autoRank === 'boolean') task.autoRank = opts.autoRank;
    task.updatedAt = Date.now();
    this.persist();

    if (!this.timers.has(id)) {
      this.startResumePolling(id);
    }
  }

  /** Polls Celery resume parsing status globally (survives navigation AND page refresh!). */
  private startResumePolling(id: string) {
    this.clearTimers(id);
    const pollTick = async () => {
      const task = this.tasks.find((t) => t.id === id);
      if (!task || task.stage === 'completed' || task.stage === 'failed' || task.stage === 'waiting_connection') {
        this.clearTimers(id);
        return;
      }
      if (!networkStatus.isConnected) {
        this.pauseForConnection(id, 'Connection lost — waiting to resume resume-analysis tracking…');
        return;
      }

      const allIds = task.resumeIds ?? [];
      if (allIds.length === 0) return;

      const doneSet = new Set(task.completedResumeIds ?? []);
      const failSet = new Set(task.failedResumeIds ?? []);
      const pending = allIds.filter((rid) => !doneSet.has(rid) && !failSet.has(rid));

      let newlyCompleted = 0;
      let newlyFailed = 0;
      let networkErrors = 0;

      for (const rid of pending) {
        try {
          const s = await resumeStatus(rid);
          const st = String(s.parse_status ?? s.status ?? '').toLowerCase();
          if (st === 'completed') {
            doneSet.add(rid);
            newlyCompleted += 1;
          } else if (st === 'failed') {
            failSet.add(rid);
            newlyFailed += 1;
          }
        } catch (err) {
          if (isNetworkIssue(err)) networkErrors += 1;
        }
      }

      if (pending.length > 0 && networkErrors === pending.length) {
        this.pauseForConnection(id, 'Connection lost — waiting to resume resume-analysis tracking…');
        return;
      }

      task.completedResumeIds = [...doneSet];
      task.failedResumeIds = [...failSet];
      const total = Math.max(task.totalFiles ?? allIds.length, allIds.length);
      task.doneFiles = doneSet.size;
      task.updatedAt = Date.now();

      if (newlyCompleted > 0) {
        toast.info(
          `${task.jobName} · Analyzed`,
          `${doneSet.size} of ${total} resume${total === 1 ? '' : 's'} analyzed and ready.`
        );
      }
      if (newlyFailed > 0) {
        toast.error(
          `${task.jobName} · Analysis failed`,
          `${newlyFailed} resume${newlyFailed === 1 ? '' : 's'} could not be parsed.`
        );
      }

      const allSettled = doneSet.size + failSet.size >= total && allIds.length >= total;
      if (!allSettled) {
        if (task.stage !== 'uploading') {
          task.stage = 'analyzing';
          task.detail = `Analyzing resumes (${doneSet.size}/${total} analyzed)…`;
          task.progress = Math.max(task.progress, Math.round(32 + (doneSet.size / Math.max(1, total)) * 28));
        }
        this.persist();
        return;
      }

      // All uploaded resumes have finished parsing!
      this.clearTimers(id);
      if (doneSet.size === 0) {
        this.fail(id, `All ${failSet.size} resume(s) failed to parse.`, `${task.jobName} · Analysis failed`);
        return;
      }

      if (task.autoRank) {
        task.retryPayload = { type: 'rank', jobId: task.jobId, options: {} };
        this.transition(id, 'verifying', 'Verifying candidate links & scoring applicants…', 66, {
          notify: true
        });
        this.simulateRankingPhases(id, { includesVerify: true, isRerun: false });
        try {
          const res = await runRanking(task.jobId);
          const verified = typeof res?.verified_count === 'number' ? res.verified_count : 0;
          if (verified > 0) {
            toast.info(
              `${task.jobName} · Verified`,
              `Completed verification checks for ${verified} applicant${verified === 1 ? '' : 's'}.`
            );
          }
          this.complete(
            id,
            `All ${doneSet.size} analyzed resume${doneSet.size === 1 ? '' : 's'} ranked${verified > 0 ? ` (${verified} verified)` : ''}.`,
            { title: `Ranking complete · ${task.jobName}`, verifiedCount: verified }
          );
        } catch (err) {
          if (isPageUnloading() || (err instanceof ApiError && err.isPageUnload)) {
            return;
          }
          if (isNetworkIssue(err)) {
            this.pauseForConnection(
              id,
              'Connection lost before auto-ranking finished — will automatically re-run when back online.'
            );
            return;
          }
          const msg = err instanceof Error ? err.message : 'Auto-ranking failed';
          this.fail(id, msg, `${task.jobName} · Ranking failed`);
        }
      } else {
        this.complete(
          id,
          `${doneSet.size} resume${doneSet.size === 1 ? '' : 's'} analyzed${failSet.size ? ` (${failSet.size} failed)` : ''}. Ready for ranking.`,
          { title: `Analyzed · ${task.jobName}` }
        );
      }
    };

    const timer = setInterval(pollTick, 2500);
    this.timers.set(id, timer);
    void pollTick();
  }

  /** Reconciles an in-flight ranking/verification task after a full browser reload. */
  private reconcileInFlightRanking(id: string) {
    this.clearTimers(id);
    let checks = 0;
    const tick = async () => {
      const task = this.tasks.find((t) => t.id === id);
      if (!task || task.stage === 'completed' || task.stage === 'failed' || task.stage === 'waiting_connection') {
        this.clearTimers(id);
        return;
      }
      if (!networkStatus.isConnected) {
        this.pauseForConnection(id, 'Connection lost while checking ranking — will reconnect automatically.');
        return;
      }
      try {
        const hist = await getRankingHistory(task.jobId);
        const latest = hist[0];
        const latestTs = latest?.created_at ?? latest?.executed_at;
        const latestMs = latestTs ? Date.parse(latestTs) : 0;
        const countIncreased =
          typeof task.runCountBefore === 'number' && hist.length > task.runCountBefore;
        const newerTimestamp = latestMs > 0 && latestMs >= task.startedAt - 2000;

        if (countIncreased || newerTimestamp) {
          this.complete(id, 'Ranking finished and scores are up to date.', {
            title: `Ranking complete · ${task.jobName}`
          });
          return;
        }
        checks += 1;
      } catch (err) {
        if (isPageUnloading()) return;
        if (isNetworkIssue(err)) {
          this.pauseForConnection(id, 'Connection lost while checking ranking — will reconnect automatically.');
          return;
        }
        checks += 1;
      }

      if (task.stage === 'analyzing') {
        task.stage = 'ranking';
      }
      task.detail =
        checks <= 2
          ? 'Reconnected — waiting for server ranking results…'
          : 'Ranking still running on server — scores will update automatically…';
      task.progress = Math.min(94, Math.max(task.progress, 48) + 2);
      task.updatedAt = Date.now();
      this.persist();

      if (checks >= 35) {
        if (task.retryPayload) {
          this.clearTimers(id);
          void this.retryTask(id, { checkServerFirst: false });
        } else {
          this.complete(id, 'Latest ranking data is ready to view.', {
            title: `Updated · ${task.jobName}`
          });
        }
      }
    };

    const timer = setInterval(tick, 3000);
    this.timers.set(id, timer);
    void tick();
  }

  /**
   * Smoothly advances an in-flight synchronous ranking/verification request through visible stages
   * so users always see clear live progress while the backend runs.
   */
  simulateRankingPhases(
    id: string,
    opts: { includesVerify?: boolean; includeNotify?: boolean; isRerun?: boolean; subject?: string } = {}
  ) {
    this.clearTimers(id);
    let step = 0;
    const timer = setInterval(() => {
      const task = this.tasks.find((t) => t.id === id);
      if (
        !task ||
        task.stage === 'completed' ||
        task.stage === 'failed' ||
        task.stage === 'waiting_connection'
      ) {
        this.clearTimers(id);
        return;
      }
      step += 1;
      const target = opts.subject ? `for ${opts.subject}` : 'for applicants';
      if (step === 1 && opts.includesVerify) {
        this.transition(id, 'verifying', `Verifying email MX, authenticity & links ${target}…`, 46, {
          notify: true
        });
      } else if (step === 2 || (step === 1 && !opts.includesVerify)) {
        this.transition(
          id,
          'ranking',
          opts.isRerun
            ? `Re-scoring requirements & updating ranks ${target}…`
            : `Scoring requirements & computing AI decisions ${target}…`,
          72,
          { notify: false }
        );
      } else if (step === 4 && opts.includeNotify) {
        this.transition(id, 'notifying', `Applying decisions & sending notifications ${target}…`, 88, {
          notify: true
        });
      } else {
        task.progress = Math.min(94, task.progress + 3);
        task.updatedAt = Date.now();
        this.persist();
      }
    }, 1800);
    this.timers.set(id, timer);
  }

  /** Moves a task to a new stage and optionally pops a concise stage-transition notification. */
  transition(
    id: string,
    stage: PipelineStage,
    detail: string,
    progress?: number,
    opts?: {
      notify?: boolean;
      notifyTitle?: string;
      doneFiles?: number;
      totalFiles?: number;
      verifiedCount?: number;
    }
  ) {
    const task = this.tasks.find((t) => t.id === id);
    if (!task) return;
    task.stage = stage;
    task.detail = detail;
    task.updatedAt = Date.now();
    if (typeof progress === 'number') {
      task.progress = Math.max(task.progress, Math.min(99, progress));
    }
    if (typeof opts?.doneFiles === 'number') task.doneFiles = opts.doneFiles;
    if (typeof opts?.totalFiles === 'number') task.totalFiles = opts.totalFiles;
    if (typeof opts?.verifiedCount === 'number') task.verifiedCount = opts.verifiedCount;
    this.persist();

    if (opts?.notify) {
      const heading = opts.notifyTitle ?? `${task.jobName} · ${STAGE_LABEL[stage]}`;
      toast.info(heading, detail, { duration: 3200 });
    }
  }

  /** Marks a task completed, pops a completion notification with optional View Ranking shortcut, and auto-clears. */
  complete(
    id: string,
    detail: string,
    opts?: {
      title?: string;
      verifiedCount?: number;
      showViewAction?: boolean;
      autoDismissMs?: number;
    }
  ) {
    this.clearTimers(id);
    const task = this.tasks.find((t) => t.id === id);
    if (!task) return;
    const now = Date.now();
    task.stage = 'completed';
    task.progress = 100;
    task.detail = detail;
    task.updatedAt = now;
    task.finishedAt = now;
    if (typeof opts?.verifiedCount === 'number') task.verifiedCount = opts.verifiedCount;
    this.persist();

    this.lastCompleted = { jobId: task.jobId, kind: task.kind, at: now };

    const popupTitle = opts?.title ?? `Completed · ${task.jobName}`;
    const showAction =
      opts?.showViewAction ??
      (typeof window !== 'undefined' && !window.location.pathname.includes(`/jobs/${task.jobId}/applicants`));

    toast.success(popupTitle, detail, {
      duration: 5500,
      action: showAction
        ? {
            label: 'View ranking',
            onClick: () => {
              goto(`/jobs/${task.jobId}/applicants`);
            }
          }
        : undefined
    });

    const ms = opts?.autoDismissMs ?? 10000;
    if (ms > 0) {
      const dt = setTimeout(() => this.dismiss(id), ms);
      this.dismissTimers.set(id, dt);
    }
  }

  /** Marks a task failed and surfaces a clear error popup. Never overwrites active state during a browser refresh. */
  fail(id: string, detail: string, title?: string) {
    if (isPageUnloading()) return;
    this.clearTimers(id);
    const task = this.tasks.find((t) => t.id === id);
    if (!task) return;
    const now = Date.now();
    task.stage = 'failed';
    task.detail = detail;
    task.updatedAt = now;
    task.finishedAt = now;
    this.persist();

    toast.error(title ?? `${task.jobName} · Process failed`, detail, {
      action: task.retryPayload
        ? {
            label: 'Retry',
            onClick: () => {
              void this.retryTask(id);
            }
          }
        : undefined
    });

    // Keep retryable failures visible longer so user can click Retry
    const dt = setTimeout(() => this.dismiss(id), task.retryPayload ? 25000 : 12000);
    this.dismissTimers.set(id, dt);
  }

  dismiss(id: string) {
    this.clearTimers(id);
    this.tasks = this.tasks.filter((t) => t.id !== id);
    this.persist();
  }

  clearAll() {
    for (const t of this.tasks) this.clearTimers(t.id);
    this.tasks = [];
    this.hydrated = false;
    this.persist();
  }
}

export const pipelineProgress = new PipelineProgressStore();
