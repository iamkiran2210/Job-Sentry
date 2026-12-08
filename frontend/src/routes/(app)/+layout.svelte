<script lang="ts">
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { logout } from '$lib/services/auth';
  import NoCompany from '$lib/components/NoCompany.svelte';
  import LogoMark from '$lib/components/LogoMark.svelte';
  import PipelineProgressBar from '$lib/components/PipelineProgressBar.svelte';

  import * as Sidebar from '$lib/components/ui/sidebar';
  import * as Breadcrumb from '$lib/components/ui/breadcrumb';
  import * as Avatar from '$lib/components/ui/avatar';
  import * as DropdownMenu from '$lib/components/ui/dropdown-menu';
  import { Separator } from '$lib/components/ui/separator';
  import { Alert, AlertDescription, AlertTitle } from '$lib/components/ui/alert';
  import { Badge } from '$lib/components/ui/badge';

  import {
    LayoutDashboard,
    Briefcase,
    Users,
    ChartColumn,
    Database,
    Building2,
    CreditCard,
    Settings,
    LogOut,
    ChevronDown,
    AlertTriangle,
    KeyRound
  } from '@lucide/svelte';
  import { onMount } from 'svelte';
  import { pageTitleStore } from '$lib/stores/page-title.svelte';
  import { pipelineProgress } from '$lib/stores/pipeline-progress.svelte';
  import { networkStatus } from '$lib/stores/network.svelte';
  import { getBillingStatus } from '$lib/services/billing';

  let { data, children } = $props();
  let missingUserApiKey = $state(false);

  onMount(() => {
    networkStatus.init();
    pipelineProgress.hydrateAndResume();
    if (data.hasCompany) {
      getBillingStatus()
        .then((b) => {
          missingUserApiKey = !b.byok_api_key_configured;
        })
        .catch(() => {});
    }
    const onBillingUpdated = (ev: Event) => {
      const detail = (ev as CustomEvent<{ configured?: boolean }>).detail;
      if (typeof detail?.configured === 'boolean') {
        missingUserApiKey = !detail.configured;
      }
    };
    window.addEventListener('js:billing-updated', onBillingUpdated);
    return () => window.removeEventListener('js:billing-updated', onBillingUpdated);
  });

  const primaryNav = [
    { label: 'Overview', href: '/dashboard', icon: LayoutDashboard },
    { label: 'Jobs', href: '/jobs', icon: Briefcase },
    { label: 'Candidates', href: '/candidates', icon: Users },
    { label: 'Analytics', href: '/analytics', icon: ChartColumn }
  ];

  const workspaceNav = [
    { label: 'Company', href: '/company', icon: Building2 },
    { label: 'Billing & AI', href: '/billing', icon: CreditCard },
    { label: 'Data', href: '/data', icon: Database },
    { label: 'Settings', href: '/settings', icon: Settings }
  ];

  const display = $derived(data.user.name || data.user.email);
  const initials = $derived(
    display
      .split(/[\s@.]+/)
      .filter(Boolean)
      .map((s: string) => s[0])
      .slice(0, 2)
      .join('')
      .toUpperCase()
  );

  const gated = $derived(
    ['/dashboard', '/jobs', '/candidates', '/analytics', '/data', '/billing'].some((p) =>
      page.url.pathname.startsWith(p)
    )
  );

  const isUuid = (s: string) =>
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(s);

  const BREADCRUMB_LABELS: Record<string, string> = {
    dashboard: 'Overview',
    billing: 'Billing & AI',
    data: 'Data Explorer',
    company: 'Company',
    settings: 'Settings',
    jobs: 'Jobs',
    candidates: 'Candidates',
    analytics: 'Analytics',
    applicants: 'Rankings',
    upload: 'Upload Resumes',
    compare: 'Compare',
    new: 'New Job',
    edit: 'Edit'
  };

  // Derive breadcrumbs from pathname, mapping entity IDs to human readable names
  const pathSegments = $derived(
    page.url.pathname
      .split('/')
      .filter(Boolean)
      .map((seg, idx, arr) => {
        let label = pageTitleStore.getTitle(seg);
        if (!label) {
          if (isUuid(seg)) {
            const prev = arr[idx - 1];
            label =
              prev === 'jobs'
                ? 'Job Details'
                : prev === 'candidates'
                  ? 'Candidate Details'
                  : prev === 'applicants'
                    ? 'Applicant Details'
                    : 'Details';
          } else {
            label = BREADCRUMB_LABELS[seg] ?? (seg.charAt(0).toUpperCase() + seg.slice(1).replace(/-/g, ' '));
          }
        }
        return {
          label,
          href: '/' + arr.slice(0, idx + 1).join('/'),
          isLast: idx === arr.length - 1
        };
      })
  );

  async function signOut() {
    await logout();
    await goto('/login');
  }
</script>

<Sidebar.Provider>
  <div class="flex min-h-screen w-full bg-background">
    <!-- Collapsible App Shell Sidebar -->
    <Sidebar.Root class="border-sidebar-border bg-sidebar text-sidebar-foreground">
      <Sidebar.Header class="h-16 flex items-center justify-center px-4 border-b border-sidebar-border/60">
        <a href="/dashboard" class="flex items-center px-1 py-1 w-full">
          <LogoMark variant="white" class="h-11 w-auto max-w-full" />
        </a>
      </Sidebar.Header>

      <Sidebar.Content class="bg-sidebar px-2 py-4 space-y-4">
        <Sidebar.Group class="bg-sidebar">
          <Sidebar.GroupLabel class="px-2 text-[11px] font-medium uppercase tracking-wider text-sidebar-foreground/50">
            Recruiting
          </Sidebar.GroupLabel>
          <Sidebar.Menu>
            {#each primaryNav as item}
              {@const active = page.url.pathname.startsWith(item.href)}
              <Sidebar.MenuItem>
                <Sidebar.MenuButton
                  isActive={active}
                  tooltipContent={item.label}
                  class={active
                    ? 'bg-primary! text-primary-foreground! font-medium shadow-xs hover:bg-primary/90!'
                    : 'bg-transparent text-sidebar-foreground hover:bg-sidebar-accent hover:text-white font-normal transition-colors'}
                >
                  {#snippet child({ props })}
                    <a href={item.href} {...props}>
                      <item.icon class="size-4 shrink-0" />
                      <span>{item.label}</span>
                    </a>
                  {/snippet}
                </Sidebar.MenuButton>
              </Sidebar.MenuItem>
            {/each}
          </Sidebar.Menu>
        </Sidebar.Group>

        <Sidebar.Group class="bg-sidebar">
          <Sidebar.GroupLabel class="px-2 text-[11px] font-medium uppercase tracking-wider text-sidebar-foreground/50">
            Workspace
          </Sidebar.GroupLabel>
          <Sidebar.Menu>
            {#each workspaceNav as item}
              {@const active = page.url.pathname.startsWith(item.href)}
              <Sidebar.MenuItem>
                <Sidebar.MenuButton
                  isActive={active}
                  tooltipContent={item.label}
                  class={active
                    ? 'bg-primary! text-primary-foreground! font-medium shadow-xs hover:bg-primary/90!'
                    : 'bg-transparent text-sidebar-foreground hover:bg-sidebar-accent hover:text-white font-normal transition-colors'}
                >
                  {#snippet child({ props })}
                    <a href={item.href} {...props}>
                      <item.icon class="size-4 shrink-0" />
                      <span>{item.label}</span>
                    </a>
                  {/snippet}
                </Sidebar.MenuButton>
              </Sidebar.MenuItem>
            {/each}
          </Sidebar.Menu>
        </Sidebar.Group>
      </Sidebar.Content>

      <Sidebar.Rail />
    </Sidebar.Root>

    <!-- Main Inset Content Area -->
    <Sidebar.Inset class="flex flex-1 flex-col min-w-0">
      <header class="sticky top-0 z-10 flex h-14 items-center justify-between gap-2 border-b border-slate-200/80 bg-white/95 backdrop-blur-xs px-3 sm:px-6">
        <div class="flex items-center gap-2 sm:gap-3 min-w-0 flex-1">
          <Sidebar.Trigger class="text-foreground hover:bg-muted shrink-0" />
          <Separator orientation="vertical" class="h-4 bg-border shrink-0" />
          <div class="min-w-0 flex-1 overflow-x-auto no-scrollbar">
            <Breadcrumb.Root class="min-w-0">
              <Breadcrumb.List class="flex-nowrap whitespace-nowrap">
                <Breadcrumb.Item class="hidden sm:inline-flex">
                  <Breadcrumb.Link href="/dashboard">Home</Breadcrumb.Link>
                </Breadcrumb.Item>
                {#each pathSegments as segment, i}
                  <Breadcrumb.Separator class={i === 0 ? 'hidden sm:inline-flex' : ''} />
                  <Breadcrumb.Item class="min-w-0">
                    {#if segment.isLast}
                      <Breadcrumb.Page class="truncate max-w-[160px] sm:max-w-none">{segment.label}</Breadcrumb.Page>
                    {:else}
                      <Breadcrumb.Link href={segment.href} class="truncate max-w-[110px] sm:max-w-none">{segment.label}</Breadcrumb.Link>
                    {/if}
                  </Breadcrumb.Item>
                {/each}
              </Breadcrumb.List>
            </Breadcrumb.Root>
          </div>
        </div>

        <div class="flex items-center gap-2 sm:gap-3 shrink-0">
          {#if data.user.role}
            <Badge variant="outline" class="hidden sm:inline-flex capitalize font-normal text-xs text-muted-foreground">
              {data.user.role}
            </Badge>
          {/if}

          <!-- Account Dropdown Menu -->
          <DropdownMenu.Root>
            <DropdownMenu.Trigger class="flex items-center gap-2 rounded-full p-1 text-sm outline-none hover:bg-muted transition-colors focus-visible:ring-2 focus-visible:ring-ring">
              <Avatar.Root class="size-8 border border-border bg-primary/10 text-primary">
                <Avatar.Fallback class="bg-primary/10 text-primary font-semibold text-xs">
                  {initials}
                </Avatar.Fallback>
              </Avatar.Root>
              <span class="hidden text-sm font-medium text-foreground md:inline-block max-w-[140px] truncate">
                {display}
              </span>
              <ChevronDown class="size-3.5 text-muted-foreground" />
            </DropdownMenu.Trigger>

            <DropdownMenu.Content align="end" class="w-56">
              <DropdownMenu.Label class="font-normal">
                <div class="flex flex-col space-y-1">
                  <p class="text-sm font-medium leading-none">{display}</p>
                  <p class="text-xs leading-none text-muted-foreground truncate">{data.user.email}</p>
                </div>
              </DropdownMenu.Label>
              <DropdownMenu.Separator />
              <DropdownMenu.Item onclick={() => goto('/company')}>
                <Building2 class="mr-2 size-4" />
                <span>Company Profile</span>
              </DropdownMenu.Item>
              <DropdownMenu.Item onclick={() => goto('/billing')}>
                <CreditCard class="mr-2 size-4" />
                <span>Billing &amp; AI Access</span>
              </DropdownMenu.Item>
              <DropdownMenu.Item onclick={() => goto('/settings')}>
                <Settings class="mr-2 size-4" />
                <span>Settings</span>
              </DropdownMenu.Item>
              <DropdownMenu.Separator />
              <DropdownMenu.Item onclick={signOut} class="text-destructive focus:text-destructive">
                <LogOut class="mr-2 size-4" />
                <span>Sign out</span>
              </DropdownMenu.Item>
            </DropdownMenu.Content>
          </DropdownMenu.Root>
        </div>
      </header>

      <PipelineProgressBar />

      <main class="flex-1 p-4 sm:p-6 md:p-8 min-w-0">
        {#if !data.hasCompany && !gated && !page.url.pathname.startsWith('/company')}
          <Alert variant="warning" class="mb-6">
            <AlertTriangle class="size-4" />
            <AlertTitle class="font-semibold">No company profile set up</AlertTitle>
            <AlertDescription>
              You have not set up a company yet. <a class="font-semibold text-yellow-800 underline hover:text-yellow-950" href="/company">Create your company</a> to start posting jobs and reviewing applicants.
            </AlertDescription>
          </Alert>
        {/if}

        {#if data.hasCompany && missingUserApiKey && !page.url.pathname.startsWith('/billing')}
          <Alert variant="info" class="mb-6">
            <KeyRound class="size-4" />
            <AlertTitle class="font-semibold">Add your AI API key to get started</AlertTitle>
            <AlertDescription>
              Job Sentry uses your own OpenAI, Google Gemini, or Anthropic API key.
              <a class="font-semibold text-blue-700 underline hover:text-blue-900" href="/billing">Add your API key in Billing &amp; AI</a>.
            </AlertDescription>
          </Alert>
        {/if}

        {#if !data.hasCompany && gated}
          <NoCompany email={data.user.email} />
        {:else}
          {@render children()}
        {/if}
      </main>
    </Sidebar.Inset>
  </div>
</Sidebar.Provider>
