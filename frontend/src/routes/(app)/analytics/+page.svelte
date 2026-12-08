<script lang="ts">
  import { getAnalytics, TABS, type Tab } from '$lib/services/analytics';
  import { listJobs } from '$lib/services/jobs';
  import Skeleton from '$lib/components/Skeleton.svelte';
  import AutoViz from '$lib/components/AutoViz.svelte';
  import { toastError } from '$lib/errors';
  import { humanize, isObj, fmtScore } from '$lib/utils';
  import type { Job } from '$lib/types/job';

  import * as Select from '$lib/components/ui/select';
  import * as Table from '$lib/components/ui/table';
  import { Button } from '$lib/components/ui/button';
  import { Input } from '$lib/components/ui/input';
  import { Alert, AlertTitle, AlertDescription } from '$lib/components/ui/alert';
  import {
    RefreshCw,
    AlertCircle,
    Database,
    X,
    ArrowUpRight
  } from '@lucide/svelte';

  const SORTS = [
    ['applications', 'Applications'],
    ['analyzed', 'Analyzed'],
    ['shortlisted', 'Shortlisted'],
    ['avg_score', 'Average score'],
    ['created_at', 'Date created']
  ] as const;

  function localIsoDate(d: Date): string {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

  function isoDaysAgo(days: number): string {
    const d = new Date();
    d.setDate(d.getDate() - days);
    return localIsoDate(d);
  }

  const todayIso = localIsoDate(new Date());

  let tab = $state<Tab>('overview');
  let preset = $state<'7d' | '30d' | '90d' | 'custom'>('30d');
  let from = $state(isoDaysAgo(29));
  let to = $state(todayIso);
  let jobId = $state('all');
  let interval = $state<'day' | 'week' | 'month'>('day');
  let sortField = $state('applications');
  let sortDir = $state<'asc' | 'desc'>('desc');
  let pg = $state(1);
  let limit = $state('10');
  let jobs = $state<Job[]>([]);
  let data = $state<unknown>(null);
  let st = $state<'loading' | 'ready' | 'error'>('loading');
  let loadSeq = 0;

  listJobs()
    .then((j) => (jobs = j))
    .catch(() => {});

  function applyPreset(p: '7d' | '30d' | '90d') {
    preset = p;
    const now = localIsoDate(new Date());
    to = now;
    if (p === '7d') {
      from = isoDaysAgo(6);
      interval = 'day';
    } else if (p === '30d') {
      from = isoDaysAgo(29);
      interval = 'day';
    } else {
      from = isoDaysAgo(89);
      interval = 'week';
    }
    pg = 1;
    load();
  }

  function onDateChange(which: 'from' | 'to', value: string) {
    if (which === 'from') from = value;
    else to = value;
    preset = 'custom';
    if (from && to && from > to) {
      if (which === 'from') to = from;
      else from = to;
    }
    pg = 1;
    load();
  }

  const hasCustomFilters = $derived(
    preset !== '30d' || jobId !== 'all' || (tab === 'overview' && interval !== 'day')
  );

  function resetFilters() {
    jobId = 'all';
    applyPreset('30d');
  }

  async function load() {
    const seq = ++loadSeq;
    st = 'loading';
    try {
      const result = await getAnalytics(tab, {
        from: from || undefined,
        to: to || undefined,
        jobId: jobId === 'all' ? undefined : jobId,
        interval,
        page: pg,
        sort: `${sortField}:${sortDir}`,
        limit: Number(limit) || 10
      });
      if (seq !== loadSeq) return;
      data = result;
      st = 'ready';
    } catch (e) {
      if (seq !== loadSeq) return;
      st = 'error';
      toastError(e, 'Could not load analytics');
    }
  }

  load();

  const pick = (t: Tab) => {
    tab = t;
    pg = 1;
    load();
  };

  interface JobMetricRow {
    id: string;
    title: string;
    applications: number;
    applied: number;
    processing: number;
    analyzed: number;
    shortlisted: number;
    rejected: number;
    withdrawn: number;
    avg_score: number | null;
    eligible: number;
    needs_review: number;
    potentially_ineligible: number;
  }

  const jobsPayload = $derived.by(() => {
    if (tab !== 'jobs' || !isObj(data)) return null;
    const rawItems = Array.isArray(data.items) ? (data.items as JobMetricRow[]) : [];
    const total = typeof data.total === 'number' ? data.total : rawItems.length;
    const totalPages = typeof data.total_pages === 'number' ? Math.max(1, data.total_pages) : 1;
    const totalApps = rawItems.reduce((s, r) => s + (Number(r.applications) || 0), 0);
    const totalShortlisted = rawItems.reduce((s, r) => s + (Number(r.shortlisted) || 0), 0);
    const scored = rawItems.map((r) => r.avg_score).filter((v): v is number => typeof v === 'number');
    const avgScore = scored.length ? scored.reduce((a, b) => a + b, 0) / scored.length : null;
    return { items: rawItems, total, totalPages, totalApps, totalShortlisted, avgScore };
  });

  interface CandidateSkillRow {
    skill: string;
    candidate_count: number;
    share: number;
  }
  interface RequiredSkillRow {
    requirement_id: string;
    skill: string;
    mandatory: boolean;
    weight: number;
    coverage_rate: number;
  }

  const skillsPayload = $derived.by(() => {
    if (tab !== 'skills' || !isObj(data)) return null;
    const candidateSkills = Array.isArray(data.top_candidate_skills)
      ? (data.top_candidate_skills as CandidateSkillRow[])
      : [];
    const requiredSkills = Array.isArray(data.top_required_skills)
      ? (data.top_required_skills as RequiredSkillRow[])
      : [];
    return { candidateSkills, requiredSkills };
  });

  const overviewPayload = $derived.by(() => {
    if (tab !== 'overview' || !isObj(data) || !isObj(data.kpis)) return null;
    const k = data.kpis as Record<string, unknown>;
    const numV = (key: string) => (typeof k[key] === 'number' ? (k[key] as number) : 0);
    const totalApps = numV('total_applications');
    const openJobs = numV('open_jobs');
    const analyzed = numV('analyzed_count');
    const shortlisted = numV('shortlisted_count');
    const rejected = numV('rejected_count');
    const avgScore = numV('average_latest_score');
    const medianScore = numV('median_latest_score');
    const reviewShare = numV('share_needing_review');
    const reviewPct = Math.round((reviewShare <= 1 ? reviewShare * 100 : reviewShare) * 10) / 10;

    return {
      cards: [
        {
          label: 'Total applications',
          value: totalApps.toLocaleString(),
          sub: `${analyzed} analyzed · ${rejected} rejected`
        },
        {
          label: 'Open roles',
          value: openJobs.toLocaleString(),
          sub: jobId === 'all' ? 'Active openings in workspace' : 'Selected job filter'
        },
        {
          label: 'Shortlisted',
          value: shortlisted.toLocaleString(),
          sub: totalApps > 0 ? `${Math.round((shortlisted / totalApps) * 100)}% shortlist rate` : 'No applicants in range'
        },
        {
          label: 'Average score',
          value: totalApps > 0 ? fmtScore(avgScore) : '—',
          sub: totalApps > 0 ? `Median ${fmtScore(medianScore)} · ${reviewPct}% to review` : 'No scored applicants'
        }
      ],
      charts: {
        ...(isObj(k.applications_per_status) ? { applications_per_status: k.applications_per_status } : {}),
        ...(isObj(data.trend) ? { application_trend: data.trend } : {})
      }
    };
  });
</script>

<div class="mx-auto max-w-6xl space-y-7 pb-6">
  <!-- Minimal Header -->
  <header class="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
    <div class="space-y-1">
      <p class="text-xs font-medium text-slate-500">Reporting &amp; insights</p>
      <h1 class="text-2xl font-semibold tracking-tight text-slate-900 sm:text-[28px]">Analytics</h1>
    </div>

    <div class="flex flex-wrap items-center gap-2.5">
      <Button
        variant="outline"
        size="sm"
        href="/data?tab=kpis"
        class="rounded-full border-slate-200/90 bg-white px-3.5 text-xs font-medium text-slate-700 hover:bg-slate-50 shadow-none"
      >
        <Database class="mr-1.5 size-3.5 text-slate-400" />
        Data Explorer
      </Button>
      <button
        type="button"
        onclick={load}
        disabled={st === 'loading'}
        aria-label="Refresh analytics"
        class="inline-flex size-8 items-center justify-center rounded-full border border-slate-200/90 bg-white text-slate-500 transition-colors hover:border-slate-300 hover:text-slate-900 disabled:opacity-50 cursor-pointer"
      >
        <RefreshCw class="size-3.5 {st === 'loading' ? 'animate-spin' : ''}" />
      </button>
    </div>
  </header>

  <!-- Signature HelloBonsai Clean Underline Navigation Tabs -->
  <div class="space-y-4">
    <nav class="flex items-center gap-6 overflow-x-auto border-b border-slate-200/80 no-scrollbar" aria-label="Analytics sections">
      {#each TABS as t}
        {@const active = tab === t}
        <button
          type="button"
          onclick={() => pick(t)}
          class={`relative pb-3 text-sm font-medium whitespace-nowrap transition-colors cursor-pointer ${
            active
              ? 'text-slate-900 after:absolute after:inset-x-0 after:bottom-0 after:h-[2px] after:rounded-full after:bg-[#00b289]'
              : 'text-slate-500 hover:text-slate-800'
          }`}
        >
          {humanize(t)}
        </button>
      {/each}
    </nav>

    <!-- Single Minimal Filter Strip -->
    <div class="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200/80 bg-white px-4 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.02)]">
      <div class="flex flex-wrap items-center gap-2.5">
        <div class="inline-flex items-center rounded-full border border-slate-200/80 bg-slate-50/70 p-0.5">
          {#each (['7d', '30d', '90d'] as const) as p}
            <button
              type="button"
              onclick={() => applyPreset(p)}
              class={`rounded-full px-3 py-1 text-xs font-medium transition-all cursor-pointer ${
                preset === p ? 'bg-white text-slate-900 shadow-2xs' : 'text-slate-500 hover:text-slate-900'
              }`}
            >
              {p}
            </button>
          {/each}
        </div>

        <div class="flex items-center gap-1.5">
          <Input
            id="from-date"
            aria-label="From date"
            type="date"
            max={to || todayIso}
            value={from}
            onchange={(e) => onDateChange('from', (e.currentTarget as HTMLInputElement).value)}
            class="h-8 w-[132px] rounded-lg border-slate-200/90 bg-white text-xs text-slate-700"
          />
          <span class="text-xs text-slate-400">–</span>
          <Input
            id="to-date"
            aria-label="To date"
            type="date"
            min={from || undefined}
            max={todayIso}
            value={to}
            onchange={(e) => onDateChange('to', (e.currentTarget as HTMLInputElement).value)}
            class="h-8 w-[132px] rounded-lg border-slate-200/90 bg-white text-xs text-slate-700"
          />
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        {#if tab !== 'jobs'}
          <div class="w-44">
            <Select.Root type="single" bind:value={jobId} onValueChange={() => load()}>
              <Select.Trigger aria-label="Filter by job" class="h-8 w-full rounded-lg border-slate-200/90 bg-white text-xs text-slate-700">
                {jobId === 'all' ? 'All jobs' : (jobs.find((j) => j.id === jobId)?.title ?? 'Selected job')}
              </Select.Trigger>
              <Select.Content>
                <Select.Item value="all">All jobs</Select.Item>
                {#each jobs as j}
                  <Select.Item value={j.id}>{j.title}</Select.Item>
                {/each}
              </Select.Content>
            </Select.Root>
          </div>
        {/if}

        {#if tab === 'overview'}
          <div class="w-32">
            <Select.Root type="single" bind:value={interval} onValueChange={() => load()}>
              <Select.Trigger aria-label="Group interval" class="h-8 w-full rounded-lg border-slate-200/90 bg-white text-xs capitalize text-slate-700">
                By {humanize(interval)}
              </Select.Trigger>
              <Select.Content>
                {#each ['day', 'week', 'month'] as i}
                  <Select.Item value={i}>By {humanize(i)}</Select.Item>
                {/each}
              </Select.Content>
            </Select.Root>
          </div>
        {/if}

        {#if tab === 'jobs'}
          <div class="w-40">
            <Select.Root
              type="single"
              bind:value={sortField}
              onValueChange={() => {
                pg = 1;
                load();
              }}
            >
              <Select.Trigger aria-label="Sort jobs by" class="h-8 w-full rounded-lg border-slate-200/90 bg-white text-xs text-slate-700">
                Sort: {SORTS.find(([v]) => v === sortField)?.[1] ?? sortField}
              </Select.Trigger>
              <Select.Content>
                {#each SORTS as [v, l]}
                  <Select.Item value={v}>{l}</Select.Item>
                {/each}
              </Select.Content>
            </Select.Root>
          </div>

          <div class="w-32">
            <Select.Root
              type="single"
              bind:value={sortDir}
              onValueChange={() => {
                pg = 1;
                load();
              }}
            >
              <Select.Trigger aria-label="Sort order" class="h-8 w-full rounded-lg border-slate-200/90 bg-white text-xs text-slate-700">
                {sortDir === 'desc' ? 'High → Low' : 'Low → High'}
              </Select.Trigger>
              <Select.Content>
                <Select.Item value="desc">High → Low</Select.Item>
                <Select.Item value="asc">Low → High</Select.Item>
              </Select.Content>
            </Select.Root>
          </div>
        {/if}

        {#if tab === 'skills'}
          <div class="w-28">
            <Select.Root type="single" bind:value={limit} onValueChange={() => load()}>
              <Select.Trigger aria-label="Top skills limit" class="h-8 w-full rounded-lg border-slate-200/90 bg-white text-xs text-slate-700">
                Top {limit}
              </Select.Trigger>
              <Select.Content>
                {#each ['5', '10', '20', '50'] as n}
                  <Select.Item value={n}>Top {n}</Select.Item>
                {/each}
              </Select.Content>
            </Select.Root>
          </div>
        {/if}

        {#if hasCustomFilters}
          <button
            type="button"
            onclick={resetFilters}
            class="inline-flex h-8 items-center gap-1 rounded-lg px-2 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-900 transition-colors cursor-pointer"
          >
            <X class="size-3.5" /> Reset
          </button>
        {/if}
      </div>
    </div>
  </div>

  <!-- Main Content Area -->
  {#if st === 'loading'}
    <Skeleton rows={2} cols={2} height="h-64" />
  {:else if st === 'error'}
    <Alert variant="destructive">
      <AlertCircle class="size-4" />
      <AlertTitle>Cannot load analytics</AlertTitle>
      <AlertDescription class="mt-2 flex items-center justify-between gap-4">
        <span>Could not retrieve reporting data for this view.</span>
        <Button variant="outline" size="sm" onclick={load}>
          <RefreshCw class="mr-1.5 size-3.5" /> Try again
        </Button>
      </AlertDescription>
    </Alert>
  {:else if tab === 'overview' && overviewPayload}
    {@const ov = overviewPayload}
    <section class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {#each ov.cards as c}
        <div class="flex flex-col justify-between rounded-2xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <span class="text-xs font-medium text-slate-500">{c.label}</span>
          <div class="mt-3 text-[28px] font-semibold leading-none tracking-tight text-slate-900 tabular-nums">
            {c.value}
          </div>
          <p class="mt-3 truncate text-xs text-slate-500">{c.sub}</p>
        </div>
      {/each}
    </section>

    <div class="rounded-2xl border border-slate-200/80 bg-white p-1 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
      <AutoViz value={ov.charts} stats={false} rootTitle="Overview" />
    </div>
  {:else if tab === 'jobs' && jobsPayload}
    {@const jp = jobsPayload}
    <section class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {#each [
        ['Total roles', String(jp.total)],
        ['Applications', jp.totalApps.toLocaleString()],
        ['Shortlisted', jp.totalShortlisted.toLocaleString()],
        ['Average score', jp.avgScore !== null ? `${jp.avgScore.toFixed(1)}%` : '—']
      ] as [label, val]}
        <div class="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <span class="text-xs font-medium text-slate-500">{label}</span>
          <div class="mt-3 text-[28px] font-semibold leading-none tracking-tight text-slate-900 tabular-nums">
            {val}
          </div>
        </div>
      {/each}
    </section>

    {#if jp.items.length === 0}
      <div class="rounded-2xl border border-slate-200/80 bg-white p-14 text-center text-sm text-slate-500">
        No jobs found for the selected date range.
      </div>
    {:else}
      <!-- Minimal Bonsai-style Job Performance Table -->
      <section class="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div class="border-b border-slate-100 px-6 py-4">
          <h2 class="text-sm font-semibold text-slate-900">Role performance</h2>
          <p class="mt-0.5 text-xs text-slate-500">Volume, stage conversion, average score, and mandatory fit</p>
        </div>

        <div class="overflow-x-auto">
          <Table.Root>
            <Table.Header>
              <Table.Row class="border-slate-100 bg-slate-50/60 hover:bg-slate-50/60">
                <Table.Head class="px-6 py-3 text-left text-[11px] font-medium uppercase tracking-wider text-slate-500">Role</Table.Head>
                <Table.Head class="py-3 text-center text-[11px] font-medium uppercase tracking-wider text-slate-500">Applicants</Table.Head>
                <Table.Head class="py-3 text-center text-[11px] font-medium uppercase tracking-wider text-slate-500">Analyzed</Table.Head>
                <Table.Head class="py-3 text-center text-[11px] font-medium uppercase tracking-wider text-slate-500">Shortlisted</Table.Head>
                <Table.Head class="py-3 text-center text-[11px] font-medium uppercase tracking-wider text-slate-500">Rejected</Table.Head>
                <Table.Head class="py-3 text-left text-[11px] font-medium uppercase tracking-wider text-slate-500">Avg score</Table.Head>
                <Table.Head class="py-3 text-center text-[11px] font-medium uppercase tracking-wider text-slate-500">Eligibility</Table.Head>
                <Table.Head class="px-6 py-3 text-right text-[11px] font-medium uppercase tracking-wider text-slate-500"></Table.Head>
              </Table.Row>
            </Table.Header>
            <Table.Body>
              {#each jp.items as r (r.id)}
                <Table.Row class="border-slate-100 transition-colors hover:bg-slate-50/60">
                  <Table.Cell class="px-6 py-3.5 font-medium text-slate-900">
                    <a href={`/jobs/${r.id}/applicants`} class="hover:text-[#00b289] transition-colors">
                      {r.title}
                    </a>
                  </Table.Cell>
                  <Table.Cell class="py-3.5 text-center font-medium text-slate-900 tabular-nums">{r.applications}</Table.Cell>
                  <Table.Cell class="py-3.5 text-center text-slate-600 tabular-nums">{r.analyzed}</Table.Cell>
                  <Table.Cell class="py-3.5 text-center font-medium text-[#009c77] tabular-nums">{r.shortlisted}</Table.Cell>
                  <Table.Cell class="py-3.5 text-center text-slate-500 tabular-nums">{r.rejected}</Table.Cell>
                  <Table.Cell class="py-3.5">
                    {#if r.avg_score !== null}
                      <div class="flex items-center gap-2.5 min-w-[110px]">
                        <div class="h-1.5 w-14 overflow-hidden rounded-full bg-slate-100">
                          <div
                            class="h-full rounded-full"
                            style={`width:${Math.min(100, Math.max(0, r.avg_score))}%; background-color:${r.avg_score >= 70 ? '#00b289' : r.avg_score >= 45 ? '#2457d6' : '#94a3b8'}`}
                          ></div>
                        </div>
                        <span class="text-xs font-medium text-slate-800 tabular-nums">
                          {fmtScore(r.avg_score)}
                        </span>
                      </div>
                    {:else}
                      <span class="text-xs text-slate-400">—</span>
                    {/if}
                  </Table.Cell>
                  <Table.Cell class="py-3.5 text-center">
                    <div class="inline-flex items-center gap-1.5 text-[11px] tabular-nums">
                      <span class="rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700">
                        {r.eligible} pass
                      </span>
                      {#if r.needs_review > 0}
                        <span class="rounded-full bg-amber-50 px-2 py-0.5 font-medium text-amber-700">
                          {r.needs_review} rev
                        </span>
                      {/if}
                      {#if r.potentially_ineligible > 0}
                        <span class="rounded-full bg-slate-100 px-2 py-0.5 font-medium text-slate-600">
                          {r.potentially_ineligible} gap
                        </span>
                      {/if}
                    </div>
                  </Table.Cell>
                  <Table.Cell class="px-6 py-3.5 text-right">
                    <a
                      href={`/jobs/${r.id}/applicants`}
                      class="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900 transition-colors"
                    >
                      Rankings <ArrowUpRight class="size-3" />
                    </a>
                  </Table.Cell>
                </Table.Row>
              {/each}
            </Table.Body>
          </Table.Root>
        </div>

        <div class="flex items-center justify-between border-t border-slate-100 px-6 py-3.5 text-xs text-slate-500">
          <span>Showing {jp.items.length} of {jp.total} job{jp.total === 1 ? '' : 's'}</span>
          <div class="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={pg <= 1}
              onclick={() => {
                pg--;
                load();
              }}
              class="h-7 rounded-full border-slate-200 px-3 text-xs shadow-none"
            >
              Previous
            </Button>
            <span class="px-1 font-medium text-slate-700">Page {pg} of {jp.totalPages}</span>
            <Button
              variant="outline"
              size="sm"
              disabled={pg >= jp.totalPages}
              onclick={() => {
                pg++;
                load();
              }}
              class="h-7 rounded-full border-slate-200 px-3 text-xs shadow-none"
            >
              Next
            </Button>
          </div>
        </div>
      </section>

      <div class="rounded-2xl border border-slate-200/80 bg-white p-1 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <AutoViz
          value={{
            applications_by_job: jp.items.map((r) => ({ name: r.title, count: r.applications })),
            average_score_by_job: jp.items.map((r) => ({ name: r.title, score: r.avg_score ?? 0 }))
          }}
          stats={false}
          rootTitle="Jobs"
        />
      </div>
    {/if}
  {:else if tab === 'skills' && skillsPayload}
    {@const sp = skillsPayload}
    <div class="grid gap-6 lg:grid-cols-2 items-start">
      <!-- Top Candidate Skills -->
      <section class="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div class="pb-5">
          <h2 class="text-sm font-semibold text-slate-900">Top candidate skills</h2>
          <p class="mt-0.5 text-xs text-slate-500">Most frequent skills extracted across active resumes</p>
        </div>

        {#if sp.candidateSkills.length === 0}
          <p class="py-10 text-center text-sm text-slate-400">No candidate skills recorded in this range.</p>
        {:else}
          {@const maxCnt = Math.max(1, ...sp.candidateSkills.map((s) => s.candidate_count))}
          <ul class="space-y-4">
            {#each sp.candidateSkills as s}
              {@const sharePct = Math.round((s.share <= 1 ? s.share * 100 : s.share) * 10) / 10}
              <li class="space-y-1.5">
                <div class="flex items-center justify-between gap-2 text-xs">
                  <span class="truncate font-medium capitalize text-slate-800">{s.skill}</span>
                  <span class="shrink-0 tabular-nums text-slate-500">
                    <strong class="font-semibold text-slate-900">{s.candidate_count}</strong>
                    <span class="ml-1">({sharePct}%)</span>
                  </span>
                </div>
                <div class="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    class="h-full rounded-full bg-slate-900/80 transition-all duration-300"
                    style={`width:${Math.min(100, (s.candidate_count / maxCnt) * 100)}%`}
                  ></div>
                </div>
              </li>
            {/each}
          </ul>
        {/if}
      </section>

      <!-- Required Skill Coverage -->
      <section class="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div class="pb-5">
          <h2 class="text-sm font-semibold text-slate-900">Required skill coverage</h2>
          <p class="mt-0.5 text-xs text-slate-500">Share of applicants matching each configured requirement</p>
        </div>

        {#if sp.requiredSkills.length === 0}
          <p class="py-10 text-center text-sm text-slate-400">No skill requirements configured in this range.</p>
        {:else}
          <ul class="space-y-4">
            {#each sp.requiredSkills as r}
              {@const covRatio = r.coverage_rate <= 1 ? r.coverage_rate : r.coverage_rate / 100}
              {@const covPct = Math.round(covRatio * 1000) / 10}
              <li class="space-y-1.5">
                <div class="flex items-center justify-between gap-2 text-xs">
                  <div class="flex items-center gap-2 min-w-0">
                    <span class="truncate font-medium text-slate-800">{r.skill}</span>
                    <span
                      class={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                        r.mandatory
                          ? 'bg-slate-900 text-white'
                          : 'bg-slate-100 text-slate-600'
                      }`}
                    >
                      {r.mandatory ? 'Mandatory' : `${Math.round(r.weight <= 1 ? r.weight * 100 : r.weight)}%`}
                    </span>
                  </div>
                  <span class="shrink-0 font-semibold text-slate-900 tabular-nums">{covPct}%</span>
                </div>
                <div class="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    class="h-full rounded-full transition-all duration-300"
                    style={`width:${Math.min(100, covPct)}%; background-color:${covPct >= 65 ? '#00b289' : covPct >= 35 ? '#2457d6' : '#94a3b8'}`}
                  ></div>
                </div>
              </li>
            {/each}
          </ul>
        {/if}
      </section>
    </div>
  {:else}
    <!-- Candidates & Pipeline Tabs -->
    <div class="rounded-2xl border border-slate-200/80 bg-white p-1 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
      <AutoViz value={data} rootTitle={humanize(tab)} />
    </div>
  {/if}
</div>
