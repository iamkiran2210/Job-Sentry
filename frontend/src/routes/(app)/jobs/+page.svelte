<script lang="ts">
  import { listJobs } from '$lib/services/jobs';
  import { ApiError } from '$lib/services/api-client';
  import { toastError } from '$lib/errors';
  import Skeleton from '$lib/components/Skeleton.svelte';
  import StatusBadge from '$lib/components/StatusBadge.svelte';
  import { fmtDate, humanize } from '$lib/utils';
  import type { Job } from '$lib/types/job';

  import * as Table from '$lib/components/ui/table';
  import { Button } from '$lib/components/ui/button';
  import { Input } from '$lib/components/ui/input';
  import { Alert, AlertTitle, AlertDescription } from '$lib/components/ui/alert';
  import {
    Plus,
    Search,
    AlertCircle,
    RefreshCw,
    ArrowUpRight,
    UploadCloud,
    Briefcase
  } from '@lucide/svelte';

  const STATUS_TABS = ['all', 'active', 'draft', 'paused', 'closed', 'archived'] as const;

  let jobs = $state<Job[]>([]);
  let st = $state<'loading' | 'ready' | 'error'>('loading');
  let err = $state('');
  let q = $state('');
  let status = $state<(typeof STATUS_TABS)[number]>('all');

  async function load() {
    st = 'loading';
    try {
      jobs = await listJobs(status === 'all' ? undefined : status);
      st = 'ready';
    } catch (e) {
      err = e instanceof ApiError ? e.message : 'Failed to load jobs.';
      st = 'error';
      toastError(e, 'Could not load jobs');
    }
  }

  function pickStatus(next: (typeof STATUS_TABS)[number]) {
    if (status === next) return;
    status = next;
    load();
  }

  load();

  const shown = $derived(
    jobs.filter((j) =>
      `${j.title} ${j.department ?? ''} ${j.location ?? ''}`.toLowerCase().includes(q.toLowerCase())
    )
  );
</script>

<div class="mx-auto max-w-6xl space-y-6 pb-6">
  <!-- Minimal Header -->
  <header class="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
    <div class="space-y-1">
      <p class="text-xs font-medium text-slate-500">Hiring workspace</p>
      <h1 class="text-2xl font-semibold tracking-tight text-slate-900 sm:text-[28px]">Jobs</h1>
    </div>
    <div class="flex items-center gap-2.5">
      <button
        type="button"
        onclick={load}
        disabled={st === 'loading'}
        aria-label="Refresh jobs"
        class="inline-flex size-8 items-center justify-center rounded-full border border-slate-200/90 bg-white text-slate-500 transition-colors hover:border-slate-300 hover:text-slate-900 disabled:opacity-50 cursor-pointer"
      >
        <RefreshCw class="size-3.5 {st === 'loading' ? 'animate-spin' : ''}" />
      </button>
      <Button href="/jobs/new" size="sm" class="rounded-full px-4 font-medium shadow-none">
        <Plus class="mr-1.5 size-3.5" /> New job
      </Button>
    </div>
  </header>

  <!-- Unified Minimal Filter & Search Bar -->
  <div class="flex flex-col gap-3 rounded-2xl border border-slate-200/80 bg-white p-3.5 shadow-[0_1px_2px_rgba(15,23,42,0.02)] sm:flex-row sm:items-center sm:justify-between">
    <div class="flex items-center gap-1 overflow-x-auto no-scrollbar" role="tablist" aria-label="Filter jobs by status">
      {#each STATUS_TABS as s}
        <button
          type="button"
          role="tab"
          aria-selected={status === s}
          onclick={() => pickStatus(s)}
          class={`rounded-full px-3 py-1 text-xs font-medium whitespace-nowrap transition-colors cursor-pointer ${
            status === s
              ? 'bg-slate-900 text-white'
              : 'text-slate-500 hover:bg-slate-100 hover:text-slate-900'
          }`}
        >
          {s === 'all' ? 'All' : humanize(s)}
        </button>
      {/each}
    </div>

    <div class="relative w-full sm:w-64">
      <Search class="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-slate-400" />
      <Input
        type="search"
        aria-label="Search jobs"
        placeholder="Search title, team, location…"
        bind:value={q}
        class="h-8 rounded-full border-slate-200/90 bg-slate-50/60 pl-8 text-xs focus-visible:bg-white"
      />
    </div>
  </div>

  {#if st === 'loading'}
    <Skeleton rows={6} />
  {:else if st === 'error'}
    <Alert variant="destructive">
      <AlertCircle class="size-4" />
      <AlertTitle>Error loading jobs</AlertTitle>
      <AlertDescription class="mt-2 flex items-center justify-between gap-4">
        <span>{err}</span>
        <Button variant="outline" size="sm" onclick={load} class="shrink-0">
          <RefreshCw class="mr-1.5 size-3.5" /> Retry
        </Button>
      </AlertDescription>
    </Alert>
  {:else if shown.length === 0}
    <div class="rounded-2xl border border-slate-200/80 bg-white p-14 text-center space-y-3 shadow-[0_1px_2px_rgba(15,23,42,0.02)]">
      <div class="mx-auto flex size-10 items-center justify-center rounded-full bg-slate-100 text-slate-400">
        <Briefcase class="size-5" />
      </div>
      <p class="text-sm font-medium text-slate-900">
        {jobs.length ? 'No jobs match your filters' : 'No jobs created yet'}
      </p>
      <p class="text-xs text-slate-500">
        {jobs.length
          ? 'Try clearing your search or selecting another status.'
          : 'Create your first role to start uploading resumes and ranking applicants.'}
      </p>
      {#if !jobs.length}
        <div class="pt-1">
          <Button href="/jobs/new" size="sm" class="rounded-full px-4">
            <Plus class="mr-1.5 size-3.5" /> Create your first job
          </Button>
        </div>
      {/if}
    </div>
  {:else}
    <section class="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
      <div class="overflow-x-auto">
        <Table.Root>
          <Table.Header>
            <Table.Row class="border-slate-100 bg-slate-50/60 hover:bg-slate-50/60">
              <Table.Head class="px-6 py-3 text-left text-[11px] font-medium uppercase tracking-wider text-slate-500">Role</Table.Head>
              <Table.Head class="py-3 text-left text-[11px] font-medium uppercase tracking-wider text-slate-500">Department</Table.Head>
              <Table.Head class="py-3 text-left text-[11px] font-medium uppercase tracking-wider text-slate-500">Location</Table.Head>
              <Table.Head class="py-3 text-center text-[11px] font-medium uppercase tracking-wider text-slate-500">Status</Table.Head>
              <Table.Head class="py-3 text-right text-[11px] font-medium uppercase tracking-wider text-slate-500">Created</Table.Head>
              <Table.Head class="px-6 py-3 text-right text-[11px] font-medium uppercase tracking-wider text-slate-500">Quick actions</Table.Head>
            </Table.Row>
          </Table.Header>
          <Table.Body>
            {#each shown as j (j.id)}
              <Table.Row class="border-slate-100 transition-colors hover:bg-slate-50/60">
                <Table.Cell class="px-6 py-3.5 text-left font-medium">
                  <a class="font-semibold text-slate-900 hover:text-primary transition-colors" href={`/jobs/${j.id}`}>
                    {j.title}
                  </a>
                </Table.Cell>
                <Table.Cell class="py-3.5 text-left text-xs text-slate-600">
                  {j.department || '—'}
                </Table.Cell>
                <Table.Cell class="py-3.5 text-left text-xs text-slate-600">
                  {j.location ? `${j.location} · ${humanize(j.work_mode)}` : humanize(j.work_mode)}
                </Table.Cell>
                <Table.Cell class="py-3.5 text-center">
                  <StatusBadge status={j.status} />
                </Table.Cell>
                <Table.Cell class="py-3.5 text-right text-xs text-slate-500 tabular-nums">
                  {fmtDate(j.created_at)}
                </Table.Cell>
                <Table.Cell class="px-6 py-3.5 text-right">
                  <div class="inline-flex items-center gap-3 text-xs">
                    <a
                      href={`/jobs/${j.id}/upload`}
                      class="inline-flex items-center gap-1 font-medium text-slate-500 hover:text-slate-900 transition-colors"
                      title="Upload resumes"
                    >
                      <UploadCloud class="size-3.5" />
                      <span class="hidden md:inline">Upload</span>
                    </a>
                    <a
                      href={`/jobs/${j.id}/applicants`}
                      class="inline-flex items-center gap-1 font-medium text-primary hover:underline"
                    >
                      Rankings
                      <ArrowUpRight class="size-3.5" />
                    </a>
                  </div>
                </Table.Cell>
              </Table.Row>
            {/each}
          </Table.Body>
        </Table.Root>
      </div>
    </section>
  {/if}
</div>
