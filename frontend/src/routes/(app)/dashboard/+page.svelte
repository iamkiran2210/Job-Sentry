<script lang="ts">
  import { getOverview, getAnalytics } from '$lib/services/analytics';
  import { listJobs } from '$lib/services/jobs';
  import Skeleton from '$lib/components/Skeleton.svelte';
  import StatusBadge from '$lib/components/StatusBadge.svelte';
  import AutoViz from '$lib/components/AutoViz.svelte';
  import { toastError } from '$lib/errors';
  import { fmtScore, humanize, isObj } from '$lib/utils';
  import type { Job } from '$lib/types/job';

  import { Alert, AlertTitle, AlertDescription } from '$lib/components/ui/alert';
  import { Button } from '$lib/components/ui/button';
  import {
    RefreshCw,
    AlertCircle,
    Plus,
    ArrowUpRight,
    ArrowRight,
    Users,
    Briefcase,
    CheckCircle2,
    Sparkles
  } from '@lucide/svelte';

  function localIsoDate(d: Date): string {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

  function daysAgoIso(days: number): string {
    const d = new Date();
    d.setDate(d.getDate() - days);
    return localIsoDate(d);
  }

  let range = $state<'7d' | '30d' | '90d'>('30d');
  let phase = $state<'loading' | 'ready' | 'error'>('loading');
  let overview = $state<Record<string, unknown> | null>(null);
  let pipeline = $state<Record<string, unknown> | null>(null);
  let jobs = $state<Job[]>([]);
  let loadSeq = 0;

  async function load() {
    const seq = ++loadSeq;
    phase = 'loading';
    const to = localIsoDate(new Date());
    const from = range === '7d' ? daysAgoIso(6) : range === '30d' ? daysAgoIso(29) : daysAgoIso(89);
    const interval: 'day' | 'week' = range === '90d' ? 'week' : 'day';
    try {
      const [ov, pipe, jobList] = await Promise.allSettled([
        getOverview({ from, to, interval }),
        getAnalytics('pipeline', { from, to }),
        listJobs()
      ]);
      if (seq !== loadSeq) return;
      if (ov.status === 'rejected') throw ov.reason;
      overview = isObj(ov.value) ? ov.value : null;
      pipeline = pipe.status === 'fulfilled' && isObj(pipe.value) ? pipe.value : null;
      jobs = jobList.status === 'fulfilled' ? jobList.value : [];
      phase = 'ready';
    } catch (e) {
      if (seq !== loadSeq) return;
      phase = 'error';
      toastError(e, 'Could not load dashboard');
    }
  }

  function setRange(r: '7d' | '30d' | '90d') {
    if (range === r) return;
    range = r;
    load();
  }

  load();

  const rangeLabel = $derived(range === '7d' ? 'Last 7 days' : range === '30d' ? 'Last 30 days' : 'Last 90 days');

  const kpis = $derived(isObj(overview?.kpis) ? (overview.kpis as Record<string, unknown>) : null);
  const numVal = (obj: Record<string, unknown> | null, key: string): number =>
    obj && typeof obj[key] === 'number' ? (obj[key] as number) : 0;

  const summaryCards = $derived.by(() => {
    if (!kpis) return [];
    const totalApps = numVal(kpis, 'total_applications');
    const openJobs = numVal(kpis, 'open_jobs');
    const analyzed = numVal(kpis, 'analyzed_count');
    const shortlisted = numVal(kpis, 'shortlisted_count');
    const rejected = numVal(kpis, 'rejected_count');
    const avgScore = numVal(kpis, 'average_latest_score');
    const medianScore = numVal(kpis, 'median_latest_score');
    const reviewShare = numVal(kpis, 'share_needing_review');
    const reviewPct = Math.round((reviewShare <= 1 ? reviewShare * 100 : reviewShare) * 10) / 10;

    return [
      {
        label: 'Total applications',
        value: totalApps.toLocaleString(),
        meta: `${analyzed} analyzed · ${rejected} rejected`,
        icon: Users
      },
      {
        label: 'Open roles',
        value: openJobs.toLocaleString(),
        meta: `${jobs.length} total job${jobs.length === 1 ? '' : 's'} in workspace`,
        icon: Briefcase
      },
      {
        label: 'Shortlisted',
        value: shortlisted.toLocaleString(),
        meta: totalApps > 0 ? `${Math.round((shortlisted / totalApps) * 100)}% shortlist rate` : 'No applicants yet',
        icon: CheckCircle2
      },
      {
        label: 'Average score',
        value: totalApps > 0 ? fmtScore(avgScore) : '—',
        meta: totalApps > 0 ? `Median ${fmtScore(medianScore)} · ${reviewPct}% to review` : 'Awaiting scored resumes',
        icon: Sparkles
      }
    ];
  });

  const processing = $derived(
    isObj(pipeline?.processing_outcomes)
      ? (pipeline.processing_outcomes as Record<string, number>)
      : null
  );

  interface FunnelStage {
    stage: string;
    count: number;
    pct: number;
  }

  const funnelStages = $derived.by((): FunnelStage[] => {
    if (!pipeline || !Array.isArray(pipeline.funnel)) return [];
    const raw = (pipeline.funnel as Record<string, unknown>[]).map((item) => {
      const label = String(item.stage ?? item.status ?? item.name ?? item.label ?? 'Stage');
      const count = Number(item.count ?? item.value ?? item.total ?? 0) || 0;
      return { stage: humanize(label), count };
    });
    const maxCount = Math.max(1, ...raw.map((r) => r.count));
    return raw.map((r) => ({
      ...r,
      pct: Math.round((r.count / maxCount) * 100)
    }));
  });

  const trendPayload = $derived(
    overview && isObj(overview.trend) ? { application_trend: overview.trend } : null
  );
</script>

<div class="mx-auto max-w-6xl space-y-7 pb-6">
  <!-- Minimal HelloBonsai-inspired Header -->
  <header class="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
    <div class="space-y-1">
      <p class="text-xs font-medium text-slate-500">{rangeLabel}</p>
      <h1 class="text-2xl font-semibold tracking-tight text-slate-900 sm:text-[28px]">
        Overview
      </h1>
    </div>

    <div class="flex flex-wrap items-center gap-2.5">
      <!-- Whisper-clean segmented range pill -->
      <div
        class="inline-flex items-center rounded-full border border-slate-200/90 bg-white p-0.5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
        role="group"
        aria-label="Date range"
      >
        {#each (['7d', '30d', '90d'] as const) as r}
          <button
            type="button"
            onclick={() => setRange(r)}
            class={`rounded-full px-3 py-1 text-xs font-medium transition-all cursor-pointer ${
              range === r
                ? 'bg-slate-900 text-white shadow-2xs'
                : 'text-slate-500 hover:text-slate-900'
            }`}
          >
            {r}
          </button>
        {/each}
      </div>

      <Button
        variant="outline"
        size="sm"
        href="/analytics"
        class="rounded-full border-slate-200/90 bg-white px-3.5 text-xs font-medium text-slate-700 hover:bg-slate-50 hover:text-slate-900 shadow-none"
      >
        Analytics
        <ArrowUpRight class="ml-1 size-3.5 text-slate-400" />
      </Button>

      <Button
        size="sm"
        href="/jobs/new"
        class="rounded-full bg-[#00b289] px-4 text-xs font-medium text-white hover:bg-[#009c77] shadow-none"
      >
        <Plus class="mr-1.5 size-3.5" />
        New job
      </Button>

      <button
        type="button"
        onclick={load}
        disabled={phase === 'loading'}
        aria-label="Refresh dashboard"
        class="inline-flex size-8 items-center justify-center rounded-full border border-slate-200/90 bg-white text-slate-500 transition-colors hover:border-slate-300 hover:text-slate-900 disabled:opacity-50 cursor-pointer"
      >
        <RefreshCw class="size-3.5 {phase === 'loading' ? 'animate-spin' : ''}" />
      </button>
    </div>
  </header>

  {#if phase === 'loading'}
    <Skeleton rows={2} cols={4} height="h-32" />
  {:else if phase === 'error'}
    <Alert variant="destructive">
      <AlertCircle class="size-4" />
      <AlertTitle>Cannot load dashboard data</AlertTitle>
      <AlertDescription class="mt-2 flex items-center justify-between gap-4">
        <span>Could not reach the analytics service.</span>
        <Button variant="outline" size="sm" onclick={load}>
          <RefreshCw class="mr-1.5 size-3.5" /> Try again
        </Button>
      </AlertDescription>
    </Alert>
  {:else}
    <!-- Clean 4-Card KPI Strip (Pure white, hairline border, tabular figures) -->
    {#if summaryCards.length}
      <section class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-label="Key metrics">
        {#each summaryCards as c}
          <div
            class="flex flex-col justify-between rounded-2xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition-colors hover:border-slate-300/90"
          >
            <div class="flex items-center justify-between gap-2">
              <span class="text-xs font-medium text-slate-500">{c.label}</span>
              <span class="inline-flex size-7 items-center justify-center rounded-lg bg-slate-50 text-slate-400">
                <c.icon class="size-3.5" />
              </span>
            </div>
            <div class="mt-3 text-[30px] font-semibold leading-none tracking-tight text-slate-900 tabular-nums">
              {c.value}
            </div>
            <p class="mt-3 truncate text-xs text-slate-500">
              {c.meta}
            </p>
          </div>
        {/each}
      </section>
    {/if}

    <!-- Quiet Resume Processing Status Line -->
    {#if processing}
      <section
        class="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200/80 bg-white px-6 py-3.5 text-xs shadow-[0_1px_2px_rgba(15,23,42,0.02)]"
        aria-label="Resume processing health"
      >
        <span class="font-medium text-slate-600">Resume ingestion</span>
        <div class="flex flex-wrap items-center gap-x-6 gap-y-2">
          <span class="inline-flex items-center gap-2 text-slate-500">
            <span class="size-1.5 rounded-full bg-[#00b289]"></span>
            Succeeded
            <strong class="font-semibold text-slate-900 tabular-nums">{processing.succeeded ?? 0}</strong>
          </span>
          <span class="inline-flex items-center gap-2 text-slate-500">
            <span class="size-1.5 rounded-full bg-amber-400"></span>
            In progress
            <strong class="font-semibold text-slate-900 tabular-nums">{processing.in_progress ?? 0}</strong>
          </span>
          <span class="inline-flex items-center gap-2 text-slate-500">
            <span class="size-1.5 rounded-full bg-red-500"></span>
            Failed
            <strong class="font-semibold text-slate-900 tabular-nums">{processing.failed ?? 0}</strong>
          </span>
          {#if (processing.average_processing_seconds ?? 0) > 0}
            <span class="text-slate-400">
              Avg <strong class="font-medium text-slate-700 tabular-nums">{Number(processing.average_processing_seconds).toFixed(1)}s</strong>
            </span>
          {/if}
        </div>
      </section>
    {/if}

    <!-- Main 2-Column Row: Minimal Funnel + Recent Roles -->
    <div class="grid gap-6 lg:grid-cols-12 items-start">
      <!-- Hiring Funnel Card -->
      <section class="lg:col-span-7 rounded-2xl border border-slate-200/80 bg-white p-6 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div class="flex items-center justify-between gap-2 pb-5">
          <div>
            <h2 class="text-sm font-semibold text-slate-900">Hiring funnel</h2>
            <p class="mt-0.5 text-xs text-slate-500">Candidate progression across stages</p>
          </div>
          <a
            href="/analytics"
            class="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900 transition-colors"
          >
            Full report <ArrowRight class="size-3" />
          </a>
        </div>

        {#if funnelStages.length === 0}
          <div class="py-12 text-center text-sm text-slate-400">
            No pipeline activity in this date range.
          </div>
        {:else}
          <ul class="space-y-4">
            {#each funnelStages as item, i}
              <li class="space-y-1.5">
                <div class="flex items-center justify-between text-xs">
                  <span class="font-medium text-slate-700">{item.stage}</span>
                  <span class="font-semibold text-slate-900 tabular-nums">{item.count.toLocaleString()}</span>
                </div>
                <div class="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    class="h-full rounded-full transition-all duration-500"
                    style={`width: ${Math.max(item.count > 0 ? 4 : 0, item.pct)}%; background-color: ${i === 0 ? '#0f172a' : i === funnelStages.length - 1 ? '#00b289' : '#2457d6'}; opacity: ${i === 0 ? 0.85 : 0.88}`}
                  ></div>
                </div>
              </li>
            {/each}
          </ul>
        {/if}
      </section>

      <!-- Recent Jobs Card -->
      <section class="lg:col-span-5 rounded-2xl border border-slate-200/80 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.03)] overflow-hidden">
        <div class="flex items-center justify-between gap-2 border-b border-slate-100 px-6 py-4">
          <div>
            <h2 class="text-sm font-semibold text-slate-900">Active &amp; recent jobs</h2>
            <p class="mt-0.5 text-xs text-slate-500">Open applicant rankings directly</p>
          </div>
          <a
            href="/jobs"
            class="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900 transition-colors"
          >
            View all <ArrowRight class="size-3" />
          </a>
        </div>

        {#if jobs.length === 0}
          <div class="px-6 py-12 text-center space-y-3">
            <p class="text-sm text-slate-500">No jobs posted yet.</p>
            <Button
              size="sm"
              href="/jobs/new"
              class="rounded-full bg-[#00b289] px-4 text-xs text-white hover:bg-[#009c77]"
            >
              <Plus class="mr-1.5 size-3.5" /> Create your first job
            </Button>
          </div>
        {:else}
          <ul class="divide-y divide-slate-100">
            {#each jobs.slice(0, 5) as j (j.id)}
              <li>
                <a
                  href={`/jobs/${j.id}/applicants`}
                  class="group flex items-center justify-between gap-3 px-6 py-3.5 transition-colors hover:bg-slate-50/70"
                >
                  <div class="min-w-0">
                    <p class="truncate text-sm font-medium text-slate-900 group-hover:text-[#00b289] transition-colors">
                      {j.title}
                    </p>
                    <p class="mt-0.5 truncate text-xs text-slate-500">
                      {j.department ?? 'General'}{j.location ? ` · ${j.location}` : ''}
                    </p>
                  </div>
                  <div class="flex items-center gap-2.5 shrink-0">
                    <StatusBadge status={j.status} />
                    <ArrowRight class="size-3.5 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-slate-600" />
                  </div>
                </a>
              </li>
            {/each}
          </ul>
        {/if}
      </section>
    </div>

    <!-- Application Activity Trend -->
    {#if trendPayload}
      <section class="rounded-2xl border border-slate-200/80 bg-white p-1 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <AutoViz value={trendPayload} stats={false} rootTitle="Application Trend" />
      </section>
    {/if}
  {/if}
</div>
