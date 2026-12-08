<script lang="ts">
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import {
    getJob,
    jobAction,
    listRequirements,
    addRequirement,
    updateRequirement,
    deleteRequirement,
    deleteJob,
    cleanDeleteJob,
    requestSuggestions,
    parseSuggestions,
    shapeOf
  } from '$lib/services/jobs';
  import { toast } from '$lib/stores/toast.svelte';
  import { toastError } from '$lib/errors';
  import { confirmDialog } from '$lib/stores/confirm.svelte';
  import { weightStatus, fmtPct } from '$lib/weights';
  import Skeleton from '$lib/components/Skeleton.svelte';
  import StatusBadge from '$lib/components/StatusBadge.svelte';
  import JobAccess from '$lib/components/JobAccess.svelte';
  import RequirementsPanel from '$lib/components/RequirementsPanel.svelte';
  import { humanize } from '$lib/utils';
  import type { Job, Requirement } from '$lib/types/job';

  import { Button } from '$lib/components/ui/button';
  import { Card, CardHeader, CardTitle, CardContent } from '$lib/components/ui/card';
  import { Alert, AlertTitle, AlertDescription } from '$lib/components/ui/alert';
  import {
    Users,
    UploadCloud,
    Pencil,
    Trash2,
    AlertTriangle,
    Building2,
    MapPin,
    Clock,
    Briefcase
  } from '@lucide/svelte';

  const id = page.params.jobId!;
  let job = $state<Job | null>(null);
  let reqs = $state<Requirement[]>([]);
  let st = $state<'loading' | 'ready' | 'error'>('loading');
  let busy = $state(false);

  async function load() {
    try {
      [job, reqs] = await Promise.all([getJob(id), listRequirements(id)]);
      st = 'ready';
    } catch (e) {
      st = 'error';
      toastError(e, 'Could not load job');
    }
  }

  load();

  async function run(fn: () => Promise<unknown>) {
    if (busy) return;
    busy = true;
    try {
      await fn();
    } catch (e) {
      toastError(e);
    } finally {
      busy = false;
    }
  }

  const DONE = {
    publish: 'Job is now live',
    pause: 'Job paused',
    close: 'Job closed',
    archive: 'Job archived'
  };

  const act = (a: 'publish' | 'pause' | 'close' | 'archive') =>
    run(async () => {
      await jobAction(id, a);
      job = await getJob(id);
      toast.success(DONE[a]);
    });

  const removeJob = async () => {
    const isDraft = job?.status === 'draft';
    if (
      await confirmDialog({
        title: isDraft ? 'Delete this draft?' : `Delete "${job?.title ?? 'this job'}"?`,
        message: isDraft
          ? 'The draft job and all its requirements, applications, and KPI metrics will be permanently deleted.'
          : 'This permanently deletes the job along with all its applications, resumes, scores, verification records, and KPI metrics. This cannot be undone.',
        confirmLabel: isDraft ? 'Delete draft' : 'Delete job',
        danger: true
      })
    ) {
      run(async () => {
        if (isDraft) {
          await deleteJob(id);
          toast.success('Draft deleted');
        } else {
          await cleanDeleteJob(id);
          toast.success('Job deleted', 'Job and all associated KPI data removed.');
        }
        await goto('/jobs');
      });
    }
  };

  const ws = $derived(weightStatus(reqs));
  const ACTIONS_BY_STATUS: Record<string, ('publish' | 'pause' | 'close' | 'archive')[]> = {
    draft: ['publish'],
    active: ['pause', 'close'],
    paused: ['publish', 'close'],
    closed: ['archive']
  };
  const actions = $derived(job?.status ? ACTIONS_BY_STATUS[job.status] ?? [] : []);

  async function suggest(d: string) {
    const raw = await requestSuggestions(id, d);
    const s = parseSuggestions(raw);
    if (!s.length) {
      console.warn('extract-requirements response', raw);
      toast.info('No readable suggestions', `The AI replied with: ${shapeOf(raw)}. Try a more detailed description.`);
    }
    return s;
  }

  async function withEditableJob<T>(fn: () => Promise<T>): Promise<T> {
    if (job?.status === 'active') {
      await jobAction(id, 'pause');
      job = await getJob(id);
    }
    return fn();
  }

  const NP = 'Not provided';
</script>

{#if st === 'loading'}
  <Skeleton rows={4} height="h-20" />
{:else if st === 'error'}
  <Alert variant="destructive">
    <AlertTriangle class="size-4" />
    <AlertTitle>Error loading job</AlertTitle>
    <AlertDescription>
      We could not load this job posting. <a class="underline font-medium" href="/jobs">Return to jobs list</a>.
    </AlertDescription>
  </Alert>
{:else if job}
  <div class="mx-auto max-w-5xl space-y-6 pb-6">
    <!-- Clean Minimal Header Section -->
    <header class="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
      <div class="space-y-2">
        <div class="flex flex-wrap items-center gap-2.5">
          <h1 class="text-2xl font-semibold tracking-tight text-slate-900 sm:text-[28px]">{job.title}</h1>
          <StatusBadge status={job.status} />
        </div>
        <div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
          <span class="inline-flex items-center gap-1.5">
            <Building2 class="size-3.5 text-slate-400" /> {job.department || 'General'}
          </span>
          {#if job.location}
            <span class="inline-flex items-center gap-1.5">
              <MapPin class="size-3.5 text-slate-400" /> {job.location}
            </span>
          {/if}
          <span class="inline-flex items-center gap-1.5">
            <Briefcase class="size-3.5 text-slate-400" /> {humanize(job.work_mode)}
          </span>
          <span class="inline-flex items-center gap-1.5">
            <Clock class="size-3.5 text-slate-400" /> {humanize(job.employment_type)}
          </span>
        </div>
      </div>

      <!-- Focused Action Controls -->
      <div class="flex flex-wrap items-center gap-2">
        <Button href={`/jobs/${id}/applicants`} size="sm" class="rounded-full px-4 font-medium shadow-none">
          <Users class="mr-1.5 size-3.5" /> Applicants
        </Button>
        <Button variant="outline" size="sm" href={`/jobs/${id}/upload`} class="rounded-full border-slate-200/90 bg-white px-3.5 shadow-none">
          <UploadCloud class="mr-1.5 size-3.5" /> Upload CVs
        </Button>

        {#each actions as a}
          <Button
            variant={a === 'publish' ? 'default' : 'outline'}
            size="sm"
            disabled={busy || (a === 'publish' && !ws.ok)}
            title={a === 'publish' && !ws.ok ? 'Preferred weights must total 100% before publishing' : undefined}
            onclick={() => act(a)}
            class="rounded-full px-3.5 capitalize shadow-none"
          >
            {a}
          </Button>
        {/each}

        <Button variant="ghost" size="sm" href={`/jobs/${id}/edit`} class="rounded-full px-3 text-slate-600">
          <Pencil class="mr-1.5 size-3.5" /> Edit
        </Button>

        <Button
          variant="ghost"
          size="icon"
          disabled={busy}
          onclick={removeJob}
          aria-label={job.status === 'draft' ? 'Delete draft' : 'Delete job'}
          title={job.status === 'draft' ? 'Delete draft' : 'Delete job'}
          class="size-8 rounded-full text-slate-400 hover:bg-red-50 hover:text-red-600"
        >
          <Trash2 class="size-4" />
        </Button>
      </div>
    </header>

    <!-- Weight validation banner (crisp white + yellow warning) -->
    {#if !ws.ok}
      <Alert variant="warning">
        <AlertTriangle class="size-4" />
        <AlertTitle class="font-semibold">Adjust requirement weights before publishing</AlertTitle>
        <AlertDescription>
          Preferred requirement weights currently total <strong>{fmtPct(ws.totalBps)}</strong>. They must total exactly 100% before this job can be published.
        </AlertDescription>
      </Alert>
    {/if}

    <!-- Description Card -->
    <Card class="rounded-2xl border-slate-200/80 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
      <CardHeader class="pb-2">
        <CardTitle class="text-sm font-semibold text-slate-900">Job description</CardTitle>
      </CardHeader>
      <CardContent>
        <p class="whitespace-pre-wrap text-sm leading-relaxed text-slate-700">{job.description}</p>
      </CardContent>
    </Card>

    <!-- Requirements Panel -->
    <RequirementsPanel
      items={reqs}
      descriptionSeed={job.description}
      onSuggest={suggest}
      onAdd={async (r) => {
        await withEditableJob(async () => {
          reqs = [...reqs, await addRequirement(id, r)];
        });
      }}
      onUpdate={async (i, patch) => {
        await withEditableJob(async () => {
          const u = await updateRequirement(id, reqs[i].id, patch);
          reqs = reqs.map((x, k) => (k === i ? { ...x, ...patch, ...u } : x));
        });
      }}
      onRemove={async (i) => {
        await withEditableJob(async () => {
          await deleteRequirement(id, reqs[i].id);
          reqs = reqs.filter((_, k) => k !== i);
        });
      }}
    />

    <!-- Access control (admin) -->
    <JobAccess jobId={id} />
  </div>
{/if}
