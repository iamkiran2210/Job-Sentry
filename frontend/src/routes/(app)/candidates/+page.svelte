<script lang="ts">
  import { buildDirectory, deleteCandidate, type DirectoryEntry } from '$lib/services/directory';
  import { toast } from '$lib/stores/toast.svelte';
  import { toastError } from '$lib/errors';
  import { confirmDialog } from '$lib/stores/confirm.svelte';
  import Skeleton from '$lib/components/Skeleton.svelte';
  import { fmtDate } from '$lib/utils';

  import * as Table from '$lib/components/ui/table';
  import { Input } from '$lib/components/ui/input';
  import { Button } from '$lib/components/ui/button';
  import { Alert, AlertTitle, AlertDescription } from '$lib/components/ui/alert';
  import { Search, AlertCircle, Trash2, Loader2, Users } from '@lucide/svelte';

  let all = $state<DirectoryEntry[]>([]);
  let st = $state<'loading' | 'ready' | 'error'>('loading');
  let q = $state('');
  let pg = $state(1);
  let deletingId = $state<string | null>(null);
  const SIZE = 25;

  async function removeCandidate(entry: DirectoryEntry) {
    if (!entry.candidateId || deletingId) return;
    const ok = await confirmDialog({
      title: `Delete ${entry.name ?? 'this candidate'}?`,
      message:
        'This permanently deletes the candidate profile and uploaded resumes. Past immutable ranking audit logs are preserved without personal data.',
      confirmLabel: 'Delete candidate',
      danger: true
    });
    if (!ok) return;
    deletingId = entry.candidateId;
    try {
      await deleteCandidate(entry.candidateId);
      all = all.filter((x) => x.candidateId !== entry.candidateId);
      toast.success('Candidate deleted', `${entry.name ?? 'Candidate'} has been removed.`);
    } catch (e) {
      toastError(e, 'Could not delete candidate');
    } finally {
      deletingId = null;
    }
  }

  buildDirectory()
    .then((d) => {
      all = d;
      st = 'ready';
    })
    .catch((e) => {
      st = 'error';
      toastError(e, 'Could not load candidates');
    });

  const filtered = $derived(
    all.filter((e) => `${e.name ?? ''} ${e.email ?? ''}`.toLowerCase().includes(q.toLowerCase()))
  );
  const pages = $derived(Math.max(1, Math.ceil(filtered.length / SIZE)));
  const rows = $derived(filtered.slice((pg - 1) * SIZE, pg * SIZE));

  function initialsOf(name?: string | null, email?: string | null) {
    const src = (name || email || '?').trim();
    return src
      .split(/[\s@.]+/)
      .filter(Boolean)
      .map((p) => p[0])
      .slice(0, 2)
      .join('')
      .toUpperCase();
  }
</script>

<div class="mx-auto max-w-6xl space-y-6 pb-6">
  <!-- Minimal Header + Inline Search -->
  <header class="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
    <div class="space-y-1">
      <p class="text-xs font-medium text-slate-500">
        {st === 'ready' ? `${all.length.toLocaleString()} candidate${all.length === 1 ? '' : 's'} in pool` : 'Talent pool'}
      </p>
      <h1 class="text-2xl font-semibold tracking-tight text-slate-900 sm:text-[28px]">Candidates</h1>
    </div>

    <div class="relative w-full sm:w-72">
      <Search class="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-slate-400" />
      <Input
        type="search"
        aria-label="Search candidates"
        placeholder="Search by name or email…"
        bind:value={q}
        oninput={() => (pg = 1)}
        class="h-9 rounded-full border-slate-200/90 bg-white pl-9 text-xs shadow-[0_1px_2px_rgba(15,23,42,0.02)]"
      />
    </div>
  </header>

  {#if st === 'loading'}
    <Skeleton rows={6} />
  {:else if st === 'error'}
    <Alert variant="destructive">
      <AlertCircle class="size-4" />
      <AlertTitle>Error loading candidate directory</AlertTitle>
      <AlertDescription>Could not retrieve candidate directory data.</AlertDescription>
    </Alert>
  {:else if rows.length === 0}
    <div class="rounded-2xl border border-slate-200/80 bg-white p-14 text-center space-y-3 shadow-[0_1px_2px_rgba(15,23,42,0.02)]">
      <div class="mx-auto flex size-10 items-center justify-center rounded-full bg-slate-100 text-slate-400">
        <Users class="size-5" />
      </div>
      <p class="text-sm font-medium text-slate-900">
        {all.length ? 'No candidates match your search' : 'No candidates yet'}
      </p>
      <p class="text-xs text-slate-500">
        {all.length
          ? 'Try a different name or email.'
          : 'Upload resumes inside any job to populate your candidate directory.'}
      </p>
      {#if !all.length}
        <div class="pt-1">
          <Button href="/jobs" variant="outline" size="sm" class="rounded-full px-4">
            Go to Jobs
          </Button>
        </div>
      {/if}
    </div>
  {:else}
    <section class="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
      <div class="overflow-x-auto">
        <Table.Root class="w-full">
          <Table.Header>
            <Table.Row class="border-slate-100 bg-slate-50/60 hover:bg-slate-50/60">
              <Table.Head class="px-6 py-3 text-left text-[11px] font-medium uppercase tracking-wider text-slate-500">Candidate</Table.Head>
              <Table.Head class="py-3 text-left text-[11px] font-medium uppercase tracking-wider text-slate-500">Email</Table.Head>
              <Table.Head class="py-3 text-center text-[11px] font-medium uppercase tracking-wider text-slate-500">Apps</Table.Head>
              <Table.Head class="py-3 text-left text-[11px] font-medium uppercase tracking-wider text-slate-500">Roles applied</Table.Head>
              <Table.Head class="py-3 text-right text-[11px] font-medium uppercase tracking-wider text-slate-500">Last applied</Table.Head>
              <Table.Head class="px-6 py-3 text-right text-[11px] font-medium uppercase tracking-wider text-slate-500"></Table.Head>
            </Table.Row>
          </Table.Header>

          <Table.Body>
            {#each rows as e (e.key)}
              <Table.Row class="border-slate-100 transition-colors hover:bg-slate-50/60">
                <Table.Cell class="px-6 py-3.5 text-left align-middle">
                  <div class="flex items-center gap-3">
                    <span class="flex size-8 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[11px] font-semibold text-slate-600">
                      {initialsOf(e.name, e.email)}
                    </span>
                    {#if e.candidateId}
                      <a class="font-medium text-slate-900 hover:text-primary transition-colors" href={`/candidates/${e.candidateId}`}>
                        {e.name ?? 'Unnamed candidate'}
                      </a>
                    {:else}
                      <span class="font-medium text-slate-900">{e.name ?? 'Unnamed candidate'}</span>
                    {/if}
                  </div>
                </Table.Cell>
                <Table.Cell class="py-3.5 text-left text-xs text-slate-500 break-all align-middle">
                  {e.email || '—'}
                </Table.Cell>
                <Table.Cell class="py-3.5 text-center text-xs font-medium text-slate-900 tabular-nums align-middle">
                  {e.applications}
                </Table.Cell>
                <Table.Cell class="py-3.5 text-left align-middle">
                  {#if e.jobs.length}
                    <div class="flex flex-wrap items-center gap-1.5">
                      {#each e.jobs.slice(0, 3) as j}
                        <span class="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-700">
                          {j}
                        </span>
                      {/each}
                      {#if e.jobs.length > 3}
                        <span class="rounded-full bg-slate-50 px-2 py-0.5 text-[11px] text-slate-500">
                          +{e.jobs.length - 3}
                        </span>
                      {/if}
                    </div>
                  {:else}
                    <span class="text-xs text-slate-400">—</span>
                  {/if}
                </Table.Cell>
                <Table.Cell class="py-3.5 text-right text-xs text-slate-500 whitespace-nowrap tabular-nums align-middle">
                  {fmtDate(e.lastApplied ?? undefined)}
                </Table.Cell>
                <Table.Cell class="px-6 py-3.5 text-right align-middle">
                  {#if e.candidateId}
                    <button
                      type="button"
                      disabled={deletingId === e.candidateId}
                      onclick={() => removeCandidate(e)}
                      class="inline-flex size-7 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-red-50 hover:text-red-600 disabled:opacity-50 cursor-pointer"
                      aria-label={`Delete ${e.name ?? 'candidate'}`}
                      title="Delete candidate"
                    >
                      {#if deletingId === e.candidateId}
                        <Loader2 class="size-3.5 animate-spin" />
                      {:else}
                        <Trash2 class="size-3.5" />
                      {/if}
                    </button>
                  {/if}
                </Table.Cell>
              </Table.Row>
            {/each}
          </Table.Body>
        </Table.Root>
      </div>

      <!-- Clean Pagination Footer -->
      <div class="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-6 py-3.5 text-xs text-slate-500">
        <span>Showing {rows.length} of {filtered.length} candidate{filtered.length === 1 ? '' : 's'}</span>
        <div class="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={pg <= 1}
            onclick={() => pg--}
            class="h-7 rounded-full border-slate-200 px-3 text-xs shadow-none"
          >
            Previous
          </Button>
          <span class="px-1 font-medium text-slate-700">Page {pg} of {pages}</span>
          <Button
            variant="outline"
            size="sm"
            disabled={pg >= pages}
            onclick={() => pg++}
            class="h-7 rounded-full border-slate-200 px-3 text-xs shadow-none"
          >
            Next
          </Button>
        </div>
      </div>
    </section>
  {/if}
</div>
