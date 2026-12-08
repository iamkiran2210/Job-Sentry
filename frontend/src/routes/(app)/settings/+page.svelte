<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { logout, getAccess, adminCheck } from '$lib/services/auth';
  import { getBillingStatus, type BillingStatusResponse } from '$lib/services/billing';
  import StatusBadge from '$lib/components/StatusBadge.svelte';
  import { humanize, isObj } from '$lib/utils';
  import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '$lib/components/ui/card';
  import { Button } from '$lib/components/ui/button';
  import { Badge } from '$lib/components/ui/badge';
  import { CreditCard, KeyRound, LogOut, ArrowRight } from '@lucide/svelte';

  let { data } = $props();

  let access = $state<Record<string, unknown> | null>(null);
  let platformAdmin = $state<boolean | null>(null);
  let billing = $state<BillingStatusResponse | null>(null);

  onMount(() => {
    getAccess().then((a) => (access = a)).catch(() => {});
    adminCheck().then((r) => (platformAdmin = r.is_admin === true)).catch(() => (platformAdmin = false));
    if (data.hasCompany) {
      getBillingStatus().then((b) => (billing = b)).catch(() => {});
    }
  });

  const s = (v: unknown) => (typeof v === 'string' ? v : '');
  const company = $derived(access && isObj(access.company_access) ? access.company_access : null);
  const jobAccess = $derived(
    access && Array.isArray(access.job_accesses) ? (access.job_accesses as Record<string, unknown>[]) : []
  );
  const display = $derived(data.user.name || data.user.email);
  const initials = $derived(
    display
      .split(/[\s@.]+/)
      .filter(Boolean)
      .map((p: string) => p[0])
      .slice(0, 2)
      .join('')
      .toUpperCase()
  );
</script>

<div class="mx-auto max-w-4xl space-y-6">
  <div class="space-y-1">
    <h1 class="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">Settings</h1>
    <p class="text-sm text-muted-foreground">Account profile, workspace permissions, and AI access mode.</p>
  </div>

  <!-- Account Card -->
  <Card class="border-border/80 shadow-none">
    <CardContent class="p-6">
      <div class="flex flex-wrap items-center gap-4">
        <span
          class="flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-base font-semibold text-primary"
          aria-hidden="true"
        >
          {initials}
        </span>
        <div class="min-w-0 flex-1">
          <h2 class="truncate text-base font-semibold text-foreground">{display}</h2>
          <p class="truncate text-sm text-muted-foreground">{data.user.email}</p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onclick={async () => {
            await logout();
            await goto('/login');
          }}
        >
          <LogOut class="mr-2 size-3.5" />
          Sign out
        </Button>
      </div>

      <dl class="mt-5 grid gap-4 border-t border-border/70 pt-5 text-sm sm:grid-cols-3">
        <div>
          <dt class="text-xs text-muted-foreground">Account role</dt>
          <dd class="mt-1 font-medium text-foreground">{humanize(data.user.role)}</dd>
        </div>
        <div>
          <dt class="text-xs text-muted-foreground">Company role</dt>
          <dd class="mt-1 font-medium text-foreground">
            {company ? humanize(s(company.role) || 'member') : 'No company yet'}
          </dd>
        </div>
        <div>
          <dt class="text-xs text-muted-foreground">Platform admin</dt>
          <dd class="mt-1 font-medium text-foreground">
            {platformAdmin === null ? 'Checking…' : platformAdmin ? 'Yes' : 'No'}
          </dd>
        </div>
      </dl>
    </CardContent>
  </Card>

  <!-- AI & Billing Summary Card -->
  {#if data.hasCompany}
    <Card class="border-border/80 shadow-none">
      <CardContent class="flex flex-wrap items-center justify-between gap-4 p-6">
        <div class="flex items-start gap-3.5">
          <div class="rounded-lg bg-muted p-2 text-foreground">
            {#if billing?.ai_access_mode === 'byok'}
              <KeyRound class="size-4" />
            {:else}
              <CreditCard class="size-4" />
            {/if}
          </div>
          <div class="space-y-1">
            <div class="flex items-center gap-2">
              <h2 class="text-sm font-semibold text-foreground">Billing &amp; AI Access</h2>
              {#if billing}
                <Badge variant="outline" class="text-[11px] font-normal">
                  {billing.ai_access_mode === 'byok'
                    ? `BYOK · ${billing.byok_provider?.toUpperCase() ?? 'Key'}`
                    : `${humanize(billing.subscription_tier)}`}
                </Badge>
              {/if}
            </div>
            <p class="text-xs text-muted-foreground">
              {billing?.status_summary ?? 'Manage your Stripe monthly subscription or connect your own AI provider API key.'}
            </p>
          </div>
        </div>

        <Button variant="outline" size="sm" onclick={() => goto('/billing')}>
          Configure
          <ArrowRight class="ml-1.5 size-3.5" />
        </Button>
      </CardContent>
    </Card>
  {/if}

  <!-- Company & Job Access -->
  <Card class="border-border/80 shadow-none">
    <CardHeader class="pb-3">
      <CardTitle class="text-base font-semibold">Workspace Access</CardTitle>
      <CardDescription class="text-xs">
        {#if company}
          Member of <strong class="text-foreground">{s(company.company_name) || s(company.name) || 'your company'}</strong> as {humanize(s(company.role) || 'member')}.
        {:else}
          You have not joined a company yet. <a href="/company" class="font-medium text-primary underline">Create one</a> or ask an admin to invite you.
        {/if}
      </CardDescription>
    </CardHeader>

    {#if jobAccess.length}
      <CardContent class="pt-0">
        <div class="overflow-x-auto rounded-lg border border-border/70">
          <table class="w-full text-left text-sm">
            <thead class="border-b border-border/70 bg-muted/30 text-xs text-muted-foreground">
              <tr>
                <th class="px-3.5 py-2.5 font-medium">Job</th>
                <th class="px-3.5 py-2.5 text-center font-medium">Status</th>
                <th class="px-3.5 py-2.5 text-center font-medium">Access</th>
                <th class="px-3.5 py-2.5 text-right font-medium">Granted via</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-border/60">
              {#each jobAccess as j}
                <tr class="hover:bg-muted/20">
                  <td class="px-3.5 py-2.5 font-medium text-foreground">
                    {s(j.job_title) || s(j.title) || 'Untitled job'}
                  </td>
                  <td class="px-3.5 py-2.5 text-center">
                    {#if s(j.status)}
                      <StatusBadge status={s(j.status)} />
                    {:else}
                      —
                    {/if}
                  </td>
                  <td class="px-3.5 py-2.5 text-center text-foreground">
                    {humanize(s(j.access_level) || 'viewer')}
                  </td>
                  <td class="px-3.5 py-2.5 text-right text-muted-foreground">
                    {humanize(s(j.access_source) || 'direct')}
                  </td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      </CardContent>
    {/if}
  </Card>
</div>
