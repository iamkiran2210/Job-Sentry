<script lang="ts">
  import { onMount } from 'svelte';
  import {
    getBillingPlans,
    getBillingStatus,
    updateBillingMode,
    createCheckoutSession,
    cancelSubscription,
    type BillingPlansResponse,
    type BillingStatusResponse,
    type SubscriptionPlanInfo
  } from '$lib/services/billing';
  import { toast } from '$lib/stores/toast.svelte';
  import { toastError } from '$lib/errors';

  import { Card, CardHeader, CardTitle, CardDescription, CardContent, CardFooter } from '$lib/components/ui/card';
  import { Button } from '$lib/components/ui/button';
  import { Input } from '$lib/components/ui/input';
  import { Label } from '$lib/components/ui/label';
  import { Badge } from '$lib/components/ui/badge';
  import { Alert, AlertTitle, AlertDescription } from '$lib/components/ui/alert';
  import { Skeleton } from '$lib/components/ui/skeleton';
  import {
    CreditCard,
    KeyRound,
    Check,
    Eye,
    EyeOff,
    Loader2,
    ShieldCheck,
    ChevronDown,
    ChevronUp,
    Trash2,
    Info,
    X,
    Lock
  } from '@lucide/svelte';

  let { data } = $props();

  let loading = $state(true);
  let plansData = $state<BillingPlansResponse | null>(null);
  let status = $state<BillingStatusResponse | null>(null);

  // Default to BYOK so users immediately see where to paste their own API key
  let selectedTab = $state<'byok' | 'subscription'>('byok');

  // Cost calculator slider (monthly candidates)
  let estCandidates = $state(400);
  let showBreakdown = $state(false);

  // BYOK form state
  let byokProvider = $state<'openai' | 'google' | 'anthropic'>('openai');
  let byokModel = $state('');
  let byokApiKey = $state('');
  let showKey = $state(false);
  let savingMode = $state(false);

  // Dummy Stripe Payment Modal state (zero real charges)
  let dummyPlan = $state<SubscriptionPlanInfo | null>(null);
  let cardName = $state('');
  let cardNumber = $state('4242 4242 4242 4242');
  let cardExpiry = $state('12 / 28');
  let cardCvc = $state('424');
  let processingDummyPayment = $state(false);
  let cancelingPlan = $state(false);

  const isAdmin = $derived(data.user?.role === 'admin');

  const PROVIDER_DEFAULTS: Record<'openai' | 'google' | 'anthropic', { label: string; model: string; placeholder: string }> = {
    openai: { label: 'OpenAI', model: 'openai:gpt-5.4', placeholder: 'sk-proj-…' },
    google: { label: 'Google Gemini', model: 'google:gemini-2.5-flash', placeholder: 'AIzaSy…' },
    anthropic: { label: 'Anthropic Claude', model: 'anthropic:claude-sonnet-4-5', placeholder: 'sk-ant-…' }
  };

  const recommendedPlan = $derived.by(() => {
    const plans = plansData?.plans ?? [];
    return plans.find((p) => estCandidates <= p.monthly_candidate_limit) ?? plans[plans.length - 1] ?? null;
  });

  const estDirectApiMonthly = $derived(
    Math.max(1, Math.round(estCandidates * (plansData?.estimated_direct_api_cost_per_candidate_usd ?? 0.036)))
  );

  const usagePct = $derived.by(() => {
    if (!status || status.ai_access_mode === 'byok' || status.monthly_candidate_limit <= 0) return 0;
    return Math.min(100, Math.round((status.monthly_candidates_used / status.monthly_candidate_limit) * 100));
  });

  function syncFormFromStatus(s: BillingStatusResponse) {
    // If user hasn't added their own API key yet, keep BYOK tab focused first
    selectedTab = s.byok_api_key_configured ? s.ai_access_mode : 'byok';
    if (s.byok_provider) byokProvider = s.byok_provider;
    byokModel = s.byok_model || PROVIDER_DEFAULTS[byokProvider].model;
    byokApiKey = '';
  }

  async function loadAll() {
    loading = true;
    try {
      const [p, s] = await Promise.all([getBillingPlans(), getBillingStatus()]);
      plansData = p;
      status = s;
      syncFormFromStatus(s);
      cardName = data.user?.name || data.user?.email || 'Demo Account';
    } catch (err) {
      toastError(err, 'Could not load billing settings');
    } finally {
      loading = false;
    }
  }

  onMount(async () => {
    await loadAll();
  });

  function onProviderChange(next: 'openai' | 'google' | 'anthropic') {
    byokProvider = next;
    byokModel = PROVIDER_DEFAULTS[next].model;
  }

  async function saveByok() {
    if (!isAdmin) return;
    savingMode = true;
    try {
      status = await updateBillingMode({
        ai_access_mode: 'byok',
        byok_provider: byokProvider,
        byok_model: byokModel.trim() || PROVIDER_DEFAULTS[byokProvider].model,
        byok_api_key: byokApiKey.trim() || null
      });
      syncFormFromStatus(status);
      window.dispatchEvent(
        new CustomEvent('js:billing-updated', { detail: { configured: status.byok_api_key_configured } })
      );
      toast.success('API key saved', `Your encrypted ${PROVIDER_DEFAULTS[byokProvider].label} key is now active.`);
    } catch (err) {
      toastError(err, 'Could not save API key');
    } finally {
      savingMode = false;
    }
  }

  async function clearSavedKey() {
    if (!isAdmin) return;
    savingMode = true;
    try {
      status = await updateBillingMode({
        ai_access_mode: 'subscription',
        clear_byok_api_key: true
      });
      syncFormFromStatus(status);
      window.dispatchEvent(
        new CustomEvent('js:billing-updated', { detail: { configured: status.byok_api_key_configured } })
      );
      toast.info('API key removed', 'Add a new AI API key before running resume analysis or ranking.');
    } catch (err) {
      toastError(err, 'Could not remove API key');
    } finally {
      savingMode = false;
    }
  }

  function openDummyCheckout(plan: SubscriptionPlanInfo) {
    if (!isAdmin) return;
    dummyPlan = plan;
  }

  async function submitDummyPayment(e: SubmitEvent) {
    e.preventDefault();
    if (!dummyPlan || processingDummyPayment) return;
    processingDummyPayment = true;
    try {
      const res = await createCheckoutSession(dummyPlan.id);
      if (res.billing_status) {
        status = res.billing_status;
      } else {
        status = await getBillingStatus();
      }
      const planName = dummyPlan.name;
      const price = dummyPlan.price_monthly_usd;
      dummyPlan = null;
      toast.success(
        `${planName} plan activated (Simulated)`,
        `Dummy payment of $${price}/mo recorded — no real charge was made.`
      );
    } catch (err) {
      toastError(err, 'Simulated payment failed');
    } finally {
      processingDummyPayment = false;
    }
  }

  async function handleCancelPlan() {
    if (!isAdmin || cancelingPlan) return;
    cancelingPlan = true;
    try {
      status = await cancelSubscription();
      toast.info('Plan canceled', 'Your simulated monthly subscription has been canceled.');
    } catch (err) {
      toastError(err, 'Could not cancel subscription');
    } finally {
      cancelingPlan = false;
    }
  }
</script>

<div class="mx-auto max-w-5xl space-y-8">
  <!-- Minimal Header -->
  <div class="flex flex-wrap items-end justify-between gap-4">
    <div class="space-y-1">
      <h1 class="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">Billing &amp; AI Access</h1>
      <p class="text-sm text-muted-foreground">
        Connect your own AI provider API key to power Job Sentry, or preview our monthly subscription tiers with simulated checkout.
      </p>
    </div>

    {#if status?.subscription_status === 'active' && isAdmin}
      <Button variant="outline" size="sm" onclick={handleCancelPlan} disabled={cancelingPlan}>
        {#if cancelingPlan}
          <Loader2 class="mr-2 size-4 animate-spin" />
        {/if}
        Cancel Simulated Plan
      </Button>
    {/if}
  </div>

  {#if loading}
    <div class="space-y-4">
      <Skeleton class="h-24 w-full rounded-xl" />
      <div class="grid gap-4 md:grid-cols-3">
        <Skeleton class="h-72 rounded-xl" />
        <Skeleton class="h-72 rounded-xl" />
        <Skeleton class="h-72 rounded-xl" />
      </div>
    </div>
  {:else if status && plansData}
    <!-- Prominent white+blue notice when user hasn't added their own API key -->
    {#if !status.byok_api_key_configured}
      <Alert variant="info">
        <Info class="size-4" />
        <AlertTitle>Your own AI API key is required</AlertTitle>
        <AlertDescription>
          Job Sentry does not use developer API keys. Add your own OpenAI, Google Gemini, or Anthropic API key below to enable resume parsing, verification, and candidate ranking.
        </AlertDescription>
      </Alert>
    {/if}

    <!-- Clean Current Status Strip -->
    <Card class="border-border/80 shadow-none">
      <CardContent class="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between">
        <div class="space-y-1.5">
          <div class="flex flex-wrap items-center gap-2">
            <Badge variant={status.byok_api_key_configured ? 'default' : 'secondary'} class="font-medium">
              {status.byok_api_key_configured ? 'Your API Key Connected' : 'API Key Required'}
            </Badge>
            {#if status.byok_api_key_configured}
              <span class="text-xs font-medium text-emerald-700">
                {status.byok_provider?.toUpperCase()} · {status.byok_api_key_masked}
              </span>
            {/if}
            {#if status.subscription_status === 'active'}
              <Badge variant="outline" class="text-[11px] font-normal capitalize">
                {status.subscription_tier} Plan · Demo
              </Badge>
            {/if}
          </div>
          <p class="text-sm text-muted-foreground">{status.status_summary}</p>
        </div>

        {#if status.ai_access_mode === 'subscription'}
          <div class="w-full sm:w-56 space-y-1.5 shrink-0">
            <div class="flex items-center justify-between text-xs text-muted-foreground">
              <span>Monthly analyses</span>
              <span class="font-medium text-foreground">
                {status.monthly_candidates_used} / {status.monthly_candidate_limit.toLocaleString()}
              </span>
            </div>
            <div class="h-1.5 w-full overflow-hidden rounded-full bg-muted">
              <div
                class="h-full rounded-full bg-primary transition-all"
                style="width: {usagePct}%"
              ></div>
            </div>
          </div>
        {:else}
          <div class="text-xs text-muted-foreground shrink-0">
            <span class="font-medium text-foreground">{status.monthly_candidates_used}</span> analyzed this month
          </div>
        {/if}
      </CardContent>
    </Card>

    <!-- Minimal 2-Option Segmented Choice -->
    <div class="grid gap-3 sm:grid-cols-2" role="tablist" aria-label="AI access mode">
      <button
        type="button"
        role="tab"
        aria-selected={selectedTab === 'byok'}
        onclick={() => (selectedTab = 'byok')}
        class="flex items-start gap-3.5 rounded-xl border p-4 text-left transition-all cursor-pointer {selectedTab === 'byok'
          ? 'border-primary bg-primary/[0.03] ring-1 ring-primary/20'
          : 'border-border bg-card hover:border-foreground/20'}"
      >
        <div class="mt-0.5 rounded-lg p-2 {selectedTab === 'byok' ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'}">
          <KeyRound class="size-4" />
        </div>
        <div class="min-w-0 flex-1 space-y-0.5">
          <div class="flex items-center justify-between gap-2">
            <span class="text-sm font-semibold text-foreground">Bring Your Own API Key</span>
            <span class="text-xs font-medium text-emerald-700">$0/mo fee</span>
          </div>
          <p class="text-xs text-muted-foreground">
            Paste your own OpenAI, Google Gemini, or Anthropic key. Encrypted at rest and used exclusively for your workspace.
          </p>
        </div>
      </button>

      <button
        type="button"
        role="tab"
        aria-selected={selectedTab === 'subscription'}
        onclick={() => (selectedTab = 'subscription')}
        class="flex items-start gap-3.5 rounded-xl border p-4 text-left transition-all cursor-pointer {selectedTab === 'subscription'
          ? 'border-primary bg-primary/[0.03] ring-1 ring-primary/20'
          : 'border-border bg-card hover:border-foreground/20'}"
      >
        <div class="mt-0.5 rounded-lg p-2 {selectedTab === 'subscription' ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'}">
          <CreditCard class="size-4" />
        </div>
        <div class="min-w-0 flex-1 space-y-0.5">
          <div class="flex items-center justify-between gap-2">
            <span class="text-sm font-semibold text-foreground">Monthly Subscription</span>
            <span class="text-xs text-muted-foreground">Simulated · No charge</span>
          </div>
          <p class="text-xs text-muted-foreground">
            Preview transparent monthly plans with a dummy Stripe payment modal (no real transaction).
          </p>
        </div>
      </button>
    </div>

    <!-- Option A: Bring Your Own API Key (BYOK) -->
    {#if selectedTab === 'byok'}
      <Card class="border-border/80 shadow-none">
        <CardHeader class="space-y-1">
          <div class="flex items-center justify-between gap-2">
            <CardTitle class="text-base font-semibold">Your AI Provider API Key</CardTitle>
            <Badge variant="outline" class="gap-1 text-xs font-normal">
              <ShieldCheck class="size-3.5 text-emerald-600" />
              Fernet Encrypted
            </Badge>
          </div>
          <CardDescription class="text-xs">
            Your key is encrypted at rest and never exposed in API responses. All resume extraction, verification, and ranking requests run exclusively on your key.
          </CardDescription>
        </CardHeader>

        <CardContent class="space-y-5">
          <div class="space-y-2">
            <Label class="text-xs font-medium">AI Provider</Label>
            <div class="grid gap-2.5 sm:grid-cols-3">
              {#each (['openai', 'google', 'anthropic'] as const) as prov}
                <button
                  type="button"
                  disabled={!isAdmin}
                  onclick={() => onProviderChange(prov)}
                  class="rounded-lg border px-3.5 py-2.5 text-left text-sm transition-colors cursor-pointer {byokProvider === prov
                    ? 'border-primary bg-primary/[0.04] font-medium text-foreground'
                    : 'border-border bg-card text-muted-foreground hover:text-foreground'}"
                >
                  <div>{PROVIDER_DEFAULTS[prov].label}</div>
                  <div class="text-[11px] text-muted-foreground">{PROVIDER_DEFAULTS[prov].model}</div>
                </button>
              {/each}
            </div>
          </div>

          <div class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <Label for="byok-key" class="text-xs font-medium">
                {PROVIDER_DEFAULTS[byokProvider].label} API Key
                {#if status.byok_api_key_configured}
                  <span class="ml-1.5 font-normal text-emerald-700">(Saved: {status.byok_api_key_masked})</span>
                {/if}
              </Label>
              <div class="relative">
                <Input
                  id="byok-key"
                  type={showKey ? 'text' : 'password'}
                  disabled={!isAdmin}
                  autocomplete="off"
                  placeholder={status.byok_api_key_configured ? 'Leave blank to keep existing key' : PROVIDER_DEFAULTS[byokProvider].placeholder}
                  bind:value={byokApiKey}
                  class="pr-10 font-mono text-xs"
                />
                <button
                  type="button"
                  onclick={() => (showKey = !showKey)}
                  aria-label={showKey ? 'Hide API key' : 'Show API key'}
                  class="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                >
                  {#if showKey}
                    <EyeOff class="size-4" />
                  {:else}
                    <Eye class="size-4" />
                  {/if}
                </button>
              </div>
            </div>

            <div class="space-y-1.5">
              <Label for="byok-model" class="text-xs font-medium">Primary Model (optional)</Label>
              <Input
                id="byok-model"
                type="text"
                disabled={!isAdmin}
                placeholder={PROVIDER_DEFAULTS[byokProvider].model}
                bind:value={byokModel}
                class="font-mono text-xs"
              />
            </div>
          </div>
        </CardContent>

        <CardFooter class="flex flex-wrap items-center justify-between gap-3 border-t border-border/70 pt-4">
          {#if status.byok_api_key_configured && isAdmin}
            <Button variant="ghost" size="sm" class="text-destructive hover:text-destructive" onclick={clearSavedKey} disabled={savingMode}>
              <Trash2 class="mr-1.5 size-3.5" />
              Remove saved key
            </Button>
          {:else}
            <span class="text-xs text-muted-foreground">
              {isAdmin ? 'Zero platform fee — billed directly by your AI provider.' : 'Only company administrators can update API keys.'}
            </span>
          {/if}

          {#if isAdmin}
            <Button onclick={saveByok} disabled={savingMode}>
              {#if savingMode}
                <Loader2 class="mr-2 size-4 animate-spin" />
                Saving…
              {:else}
                Save &amp; Use My API Key
              {/if}
            </Button>
          {/if}
        </CardFooter>
      </Card>

    <!-- Option B: Monthly Subscriptions (Dummy / Simulated Stripe Checkout) -->
    {:else}
      <div class="space-y-6">
        <Alert variant="info">
          <Info class="size-4" />
          <AlertTitle>Simulated Payment Mode</AlertTitle>
          <AlertDescription>
            Stripe checkout is running in dummy demo mode — clicking subscribe opens a simulated payment modal and never charges any card or creates real transactions.
          </AlertDescription>
        </Alert>

        <!-- Minimal Volume Estimator -->
        <Card class="border-border/80 shadow-none">
          <CardContent class="p-5 space-y-4">
            <div class="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p class="text-sm font-medium text-foreground">Estimate your monthly hiring volume</p>
                <p class="text-xs text-muted-foreground">
                  Based on ~$0.075 managed pipeline cost vs. ~$0.036 direct LLM API cost per candidate
                </p>
              </div>
              <div class="text-right">
                <span class="text-lg font-semibold text-foreground">{estCandidates.toLocaleString()}</span>
                <span class="text-xs text-muted-foreground"> candidates / month</span>
              </div>
            </div>

            <input
              type="range"
              min="50"
              max="3500"
              step="50"
              bind:value={estCandidates}
              aria-label="Estimated monthly candidates"
              class="w-full accent-primary cursor-pointer"
            />

            <div class="flex flex-wrap items-center justify-between gap-3 border-t border-border/70 pt-3 text-xs">
              <div class="text-muted-foreground">
                Recommended plan:
                {#if recommendedPlan}
                  <strong class="text-foreground">{recommendedPlan.name} (${recommendedPlan.price_monthly_usd}/mo)</strong>
                  · ~${recommendedPlan.effective_cost_per_candidate_usd.toFixed(3)}/candidate
                {/if}
              </div>
              <div class="text-muted-foreground">
                Estimated direct API cost with BYOK:
                <strong class="text-foreground">~${estDirectApiMonthly}/mo</strong>
              </div>
            </div>

            <div>
              <button
                type="button"
                onclick={() => (showBreakdown = !showBreakdown)}
                class="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
              >
                {#if showBreakdown}
                  <ChevronUp class="size-3.5" />
                  Hide cost calculation
                {:else}
                  <ChevronDown class="size-3.5" />
                  How monthly pricing is calculated
                {/if}
              </button>

              {#if showBreakdown}
                <div class="mt-3 divide-y divide-border/60 rounded-lg border border-border/70 bg-muted/20 text-xs">
                  {#each plansData.cost_breakdown as item}
                    <div class="flex items-center justify-between gap-4 px-3.5 py-2.5">
                      <div>
                        <p class="font-medium text-foreground">{item.label}</p>
                        <p class="text-muted-foreground">{item.detail}</p>
                      </div>
                      <span class="font-mono font-medium text-foreground shrink-0">
                        ${item.usd_per_candidate.toFixed(3)}
                      </span>
                    </div>
                  {/each}
                  <div class="flex items-center justify-between px-3.5 py-2.5 font-semibold text-foreground">
                    <span>Blended managed COGS / candidate</span>
                    <span class="font-mono">${plansData.estimated_total_cogs_per_candidate_usd.toFixed(3)}</span>
                  </div>
                </div>
              {/if}
            </div>
          </CardContent>
        </Card>

        <!-- 3 Minimal Pricing Cards -->
        <div class="grid gap-4 md:grid-cols-3">
          {#each plansData.plans as plan}
            {@const isCurrent =
              status.subscription_status === 'active' &&
              status.subscription_tier === plan.id}
            {@const isSuggested = recommendedPlan?.id === plan.id}
            <Card
              class="flex flex-col justify-between shadow-none transition-colors {isSuggested
                ? 'border-primary/70 ring-1 ring-primary/15'
                : 'border-border/80'}"
            >
              <CardHeader class="space-y-2 pb-4">
                <div class="flex items-center justify-between gap-2">
                  <CardTitle class="text-base font-semibold">{plan.name}</CardTitle>
                  {#if isCurrent}
                    <Badge variant="default" class="text-[11px]">Active (Demo)</Badge>
                  {:else if isSuggested}
                    <Badge variant="secondary" class="text-[11px]">Best fit</Badge>
                  {/if}
                </div>
                <CardDescription class="text-xs">{plan.tagline}</CardDescription>
                <div class="pt-2">
                  <span class="text-3xl font-bold tracking-tight text-foreground">${plan.price_monthly_usd}</span>
                  <span class="text-xs text-muted-foreground"> / month</span>
                </div>
                <p class="text-[11px] text-muted-foreground">
                  Up to {plan.monthly_candidate_limit.toLocaleString()} analyses/mo · ${plan.effective_cost_per_candidate_usd.toFixed(3)}/candidate
                </p>
              </CardHeader>

              <CardContent class="flex-1 pb-5">
                <ul class="space-y-2 text-xs text-muted-foreground">
                  {#each plan.features as feat}
                    <li class="flex items-start gap-2">
                      <Check class="mt-0.5 size-3.5 shrink-0 text-primary" />
                      <span>{feat}</span>
                    </li>
                  {/each}
                </ul>
              </CardContent>

              <CardFooter class="pt-0">
                {#if !isAdmin}
                  <Button variant="outline" disabled class="w-full text-xs">Admin required</Button>
                {:else if isCurrent}
                  <Button variant="outline" class="w-full" onclick={handleCancelPlan} disabled={cancelingPlan}>
                    Cancel Simulated Plan
                  </Button>
                {:else}
                  <Button
                    variant={isSuggested ? 'default' : 'outline'}
                    class="w-full"
                    onclick={() => openDummyCheckout(plan)}
                  >
                    Demo Checkout · ${plan.price_monthly_usd}/mo
                  </Button>
                {/if}
              </CardFooter>
            </Card>
          {/each}
        </div>
      </div>
    {/if}
  {/if}
</div>

<!-- Dummy Stripe Payment Modal (100% simulated — zero real transactions) -->
{#if dummyPlan}
  <div
    class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[1px]"
    role="dialog"
    aria-modal="true"
    aria-labelledby="dummy-pay-title"
  >
    <div class="w-full max-w-md rounded-2xl border border-blue-200 border-t-4 border-t-blue-600 bg-white p-6 shadow-xl space-y-5">
      <div class="flex items-start justify-between gap-3">
        <div>
          <div class="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-2.5 py-0.5 text-[11px] font-medium text-blue-700">
            <Lock class="size-3" />
            Simulated Stripe Checkout · No Real Charge
          </div>
          <h2 id="dummy-pay-title" class="mt-2 text-lg font-semibold text-slate-900">
            Job Sentry {dummyPlan.name} Plan
          </h2>
          <p class="text-xs text-slate-500">
            ${dummyPlan.price_monthly_usd}.00 / month · Up to {dummyPlan.monthly_candidate_limit.toLocaleString()} analyses
          </p>
        </div>
        <button
          type="button"
          onclick={() => (dummyPlan = null)}
          aria-label="Close payment modal"
          class="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
        >
          <X class="size-4" />
        </button>
      </div>

      <form onsubmit={submitDummyPayment} class="space-y-4">
        <div class="space-y-1.5">
          <Label for="dummy-card-name" class="text-xs font-medium text-slate-700">Name on card (demo)</Label>
          <Input id="dummy-card-name" bind:value={cardName} required />
        </div>

        <div class="space-y-1.5">
          <Label for="dummy-card-num" class="text-xs font-medium text-slate-700">Test card number</Label>
          <Input id="dummy-card-num" bind:value={cardNumber} class="font-mono text-xs" required />
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div class="space-y-1.5">
            <Label for="dummy-card-exp" class="text-xs font-medium text-slate-700">Expiry</Label>
            <Input id="dummy-card-exp" bind:value={cardExpiry} class="font-mono text-xs" required />
          </div>
          <div class="space-y-1.5">
            <Label for="dummy-card-cvc" class="text-xs font-medium text-slate-700">CVC</Label>
            <Input id="dummy-card-cvc" bind:value={cardCvc} class="font-mono text-xs" required />
          </div>
        </div>

        <p class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
          This is a dummy payment screen for demonstration. No card details are transmitted or charged.
        </p>

        <div class="flex items-center justify-end gap-2 pt-1">
          <Button type="button" variant="outline" size="sm" onclick={() => (dummyPlan = null)} disabled={processingDummyPayment}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={processingDummyPayment}>
            {#if processingDummyPayment}
              <Loader2 class="mr-2 size-4 animate-spin" />
              Activating…
            {:else}
              Confirm Simulated Payment (${dummyPlan.price_monthly_usd}/mo)
            {/if}
          </Button>
        </div>
      </form>
    </div>
  </div>
{/if}
