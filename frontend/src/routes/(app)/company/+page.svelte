<script lang="ts">
  import { invalidateAll } from '$app/navigation';
  import { registerUserAsAdmin } from '$lib/services/auth';
  import {
    getCompany,
    getCompanyEmailStatus,
    createCompany,
    updateCompany,
    updateCompanyEmailSettings,
    testCompanyEmailSettings,
    listMembers,
    addMember,
    removeMember,
    type CompanyInput,
    type CompanyEmailSettingsInput
  } from '$lib/services/company';
  import { ApiError } from '$lib/services/api-client';
  import { toast } from '$lib/stores/toast.svelte';
  import { toastError } from '$lib/errors';

  import { Card, CardHeader, CardTitle, CardDescription, CardContent, CardFooter } from '$lib/components/ui/card';
  import { Button } from '$lib/components/ui/button';
  import { Input } from '$lib/components/ui/input';
  import { Label } from '$lib/components/ui/label';
  import { Textarea } from '$lib/components/ui/textarea';
  import { Badge } from '$lib/components/ui/badge';
  import { Checkbox } from '$lib/components/ui/checkbox';
  import * as Select from '$lib/components/ui/select';
  import { Alert, AlertTitle, AlertDescription } from '$lib/components/ui/alert';
  import { Skeleton } from '$lib/components/ui/skeleton';
  import {
    Building2,
    Users,
    UserPlus,
    Trash2,
    Loader2,
    AlertCircle,
    Mail,
    Send,
    CheckCircle2,
    Lock
  } from '@lucide/svelte';

  let { data } = $props();

  let st = $state<'loading' | 'ready' | 'none' | 'error'>('loading');
  let f = $state<CompanyInput>({ name: '', industry: '', website: '', location: '', description: '' });
  let emailCfg = $state<{
    notification_email: string;
    notification_sender_name: string;
    notification_provider: 'auto' | 'smtp' | 'sendpulse';
    smtp_host: string;
    smtp_port: number;
    smtp_username: string;
    smtp_password: string;
    smtp_use_tls: boolean;
    smtp_password_configured: boolean;
  }>({
    notification_email: '',
    notification_sender_name: '',
    notification_provider: 'auto',
    smtp_host: '',
    smtp_port: 587,
    smtp_username: '',
    smtp_password: '',
    smtp_use_tls: true,
    smtp_password_configured: false
  });
  let testRecipient = $state('');
  let testingEmail = $state(false);
  let sendpulseVerifiedSenders = $state<string[]>([]);
  let members = $state<Record<string, unknown>[]>([]);
  let email = $state('');
  let nu = $state({ name: '', email: '', password: '' });
  let msg = $state('');
  let busy = $state(false);
  let activeTab = $state<'profile' | 'email' | 'team'>('profile');

  const s = (v: unknown) => (typeof v === 'string' ? v : '');

  const KNOWN_SMTP: Record<string, { host: string; port: number; label: string }> = {
    'gmail.com': { host: 'smtp.gmail.com', port: 587, label: 'Gmail' },
    'googlemail.com': { host: 'smtp.gmail.com', port: 587, label: 'Gmail' },
    'outlook.com': { host: 'smtp-mail.outlook.com', port: 587, label: 'Outlook' },
    'hotmail.com': { host: 'smtp-mail.outlook.com', port: 587, label: 'Outlook' },
    'live.com': { host: 'smtp-mail.outlook.com', port: 587, label: 'Outlook' },
    'office365.com': { host: 'smtp.office365.com', port: 587, label: 'Microsoft 365' },
    'zoho.com': { host: 'smtp.zoho.com', port: 587, label: 'Zoho Mail' },
    'zoho.in': { host: 'smtp.zoho.in', port: 587, label: 'Zoho Mail' },
    'yahoo.com': { host: 'smtp.mail.yahoo.com', port: 587, label: 'Yahoo Mail' },
    'icloud.com': { host: 'smtp.mail.me.com', port: 587, label: 'iCloud Mail' },
    'proton.me': { host: 'smtp.protonmail.ch', port: 587, label: 'Proton Mail' },
    'protonmail.com': { host: 'smtp.protonmail.ch', port: 587, label: 'Proton Mail' },
    'protonmail.ch': { host: 'smtp.protonmail.ch', port: 587, label: 'Proton Mail' },
    'pm.me': { host: 'smtp.protonmail.ch', port: 587, label: 'Proton Mail' }
  };

  const detectedProvider = $derived.by(() => {
    const addr = emailCfg.notification_email.trim().toLowerCase();
    const domain = addr.includes('@') ? addr.split('@')[1] : '';
    return KNOWN_SMTP[domain] ?? null;
  });

  const selectableMemberEmails = $derived.by(() => {
    const list: string[] = [];
    const userEmail = s(data.user?.email).trim().toLowerCase();
    if (userEmail) list.push(userEmail);
    for (const m of members) {
      const me = s(m.email).trim().toLowerCase();
      if (me && !list.includes(me)) list.push(me);
    }
    return list;
  });

  function pickSenderEmail(addr: string) {
    emailCfg.notification_email = addr;
    const domain = addr.includes('@') ? addr.split('@')[1].toLowerCase() : '';
    const preset = KNOWN_SMTP[domain];
    if (preset && !emailCfg.smtp_host.trim()) {
      emailCfg.smtp_host = preset.host;
      emailCfg.smtp_port = preset.port;
    }
    if (!emailCfg.smtp_username.trim()) {
      emailCfg.smtp_username = addr;
    }
  }

  const selectedEmailVerifiedInSendpulse = $derived.by(() => {
    const addr = emailCfg.notification_email.trim().toLowerCase();
    return !!addr && sendpulseVerifiedSenders.includes(addr);
  });

  const willUseSendpulseRelay = $derived.by(() => {
    const addr = emailCfg.notification_email.trim().toLowerCase();
    if (!addr) return false;
    const hasSmtp =
      (emailCfg.smtp_password.trim().length > 0 || emailCfg.smtp_password_configured) &&
      (emailCfg.smtp_host.trim().length > 0 || !!detectedProvider);
    if (emailCfg.notification_provider === 'smtp') return false;
    if (emailCfg.notification_provider === 'auto' && hasSmtp) return false;
    return !selectedEmailVerifiedInSendpulse;
  });

  async function load() {
    try {
      const c = await getCompany();
      f = {
        name: s(c.name),
        industry: s(c.industry),
        website: s(c.website),
        location: s(c.location),
        description: s(c.description)
      };
      const prov = s(c.notification_provider);
      emailCfg = {
        notification_email: s(c.notification_email),
        notification_sender_name: s(c.notification_sender_name),
        notification_provider: prov === 'smtp' || prov === 'sendpulse' ? prov : 'auto',
        smtp_host: s(c.smtp_host),
        smtp_port: typeof c.smtp_port === 'number' && c.smtp_port > 0 ? c.smtp_port : 587,
        smtp_username: s(c.smtp_username),
        smtp_password: '',
        smtp_use_tls: typeof c.smtp_use_tls === 'boolean' ? c.smtp_use_tls : true,
        smtp_password_configured: !!c.smtp_password_configured
      };
      if (!testRecipient && data.user?.email) {
        testRecipient = s(data.user.email);
      }
      st = 'ready';
      listMembers().then((m) => (members = m)).catch(() => (members = []));
      getCompanyEmailStatus()
        .then((es) => (sendpulseVerifiedSenders = es.sendpulse_verified_senders ?? []))
        .catch(() => (sendpulseVerifiedSenders = []));
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        st = 'none';
      } else {
        msg = e instanceof ApiError ? e.message : 'Something went wrong.';
        toastError(e, 'Could not load company');
        st = 'error';
      }
    }
  }

  load();

  async function run(fn: () => Promise<unknown>, done: string) {
    if (busy) return;
    busy = true;
    try {
      await fn();
      toast.success(done);
    } catch (e) {
      toastError(e);
    } finally {
      busy = false;
    }
  }

  const save = (e: SubmitEvent) => {
    e.preventDefault();
    return run(async () => {
      await (st === 'none' ? createCompany(f) : updateCompany(f));
      await Promise.all([load(), invalidateAll()]);
    }, st === 'none' ? 'Company created.' : 'Company profile saved.');
  };

  const add = () =>
    run(async () => {
      await addMember(email.trim());
      email = '';
      members = await listMembers();
    }, 'Member added.');

  const remove = (id: string) =>
    run(async () => {
      await removeMember(id);
      members = await listMembers();
    }, 'Member removed.');

  const createUser = () =>
    run(async () => {
      await registerUserAsAdmin(nu.name.trim(), nu.email.trim(), nu.password);
      nu = { name: '', email: '', password: '' };
    }, 'User created. You can now add them to the team by email.');

  function buildEmailSettingsPayload(): CompanyEmailSettingsInput {
    return {
      notification_email: emailCfg.notification_email.trim() || null,
      notification_sender_name: emailCfg.notification_sender_name.trim() || null,
      notification_provider: emailCfg.notification_provider,
      smtp_host: emailCfg.smtp_host.trim() || null,
      smtp_port: Number(emailCfg.smtp_port) || 587,
      smtp_username: emailCfg.smtp_username.trim() || null,
      smtp_password: emailCfg.smtp_password.trim() || undefined,
      smtp_use_tls: emailCfg.smtp_use_tls
    };
  }

  const saveEmailSettings = (e: SubmitEvent) => {
    e.preventDefault();
    return run(async () => {
      await updateCompanyEmailSettings(buildEmailSettingsPayload());
      emailCfg.smtp_password = '';
      await load();
    }, 'Notification sender email saved.');
  };

  const clearSavedSmtpPassword = () =>
    run(async () => {
      await updateCompanyEmailSettings({
        notification_email: emailCfg.notification_email.trim() || null,
        notification_sender_name: emailCfg.notification_sender_name.trim() || null,
        notification_provider: emailCfg.notification_provider,
        smtp_host: emailCfg.smtp_host.trim() || null,
        smtp_port: Number(emailCfg.smtp_port) || 587,
        smtp_username: emailCfg.smtp_username.trim() || null,
        clear_smtp_password: true,
        smtp_use_tls: emailCfg.smtp_use_tls
      });
      await load();
    }, 'Saved SMTP password cleared.');

  async function sendTestEmail() {
    if (testingEmail || busy) return;
    testingEmail = true;
    try {
      // Save current form selections first so the test always uses what is shown on screen!
      if (data.user.role === 'admin') {
        await updateCompanyEmailSettings(buildEmailSettingsPayload());
        emailCfg.smtp_password = '';
        await load();
      }
      const res = await testCompanyEmailSettings({
        test_recipient: testRecipient.trim() || null,
        outcome: 'shortlisted'
      });
      if (res.delivered) {
        if (res.channel === 'sendpulse_relay') {
          toast.warning(
            'Delivered via SendPulse relay (not direct sender)',
            res.reason,
            { duration: 9000 }
          );
        } else {
          toast.success(
            'Test email delivered',
            `Sent directly from ${res.sender ?? 'company email'} to ${res.recipient ?? testRecipient} (${res.channel}).`
          );
        }
      } else if (res.channel === 'audit_outbox') {
        toast.info('Logged to Audit Outbox', res.reason);
      } else {
        toast.error('Test email failed', res.reason);
      }
    } catch (e) {
      toastError(e, 'Could not send test email');
    } finally {
      testingEmail = false;
    }
  }
</script>

<div class="mx-auto max-w-4xl space-y-6">
  <div class="flex flex-wrap items-end justify-between gap-4">
    <div class="space-y-1">
      <h1 class="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">Company</h1>
      <p class="text-sm text-muted-foreground">
        {st === 'none'
          ? 'Create your organization to start posting jobs and reviewing applicants.'
          : 'Organization profile, candidate notification sender, and team access.'}
      </p>
    </div>

    {#if st === 'ready'}
      <a
        href="/billing"
        class="inline-flex items-center rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-muted-foreground hover:border-foreground/20 hover:text-foreground transition-colors"
      >
        Billing &amp; AI Access →
      </a>
    {/if}
  </div>

  {#if st === 'loading'}
    <div class="space-y-4">
      <Skeleton class="h-64 w-full rounded-xl" />
      <Skeleton class="h-48 w-full rounded-xl" />
    </div>
  {:else if st === 'error'}
    <Alert variant="destructive">
      <AlertCircle class="size-4" />
      <AlertTitle>Error loading company</AlertTitle>
      <AlertDescription>{msg}</AlertDescription>
    </Alert>
  {:else}
    {#if st === 'ready'}
      <!-- Clean Minimal Section Tabs -->
      <div class="inline-flex rounded-lg border border-border bg-muted/40 p-1" role="tablist" aria-label="Company sections">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'profile'}
          onclick={() => (activeTab = 'profile')}
          class="inline-flex items-center gap-1.5 rounded-md px-3.5 py-1.5 text-xs font-medium transition-colors {activeTab === 'profile'
            ? 'bg-card text-foreground shadow-xs'
            : 'text-muted-foreground hover:text-foreground'}"
        >
          <Building2 class="size-3.5" />
          Profile
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'email'}
          onclick={() => (activeTab = 'email')}
          class="inline-flex items-center gap-1.5 rounded-md px-3.5 py-1.5 text-xs font-medium transition-colors {activeTab === 'email'
            ? 'bg-card text-foreground shadow-xs'
            : 'text-muted-foreground hover:text-foreground'}"
        >
          <Mail class="size-3.5" />
          Notification Email
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'team'}
          onclick={() => (activeTab = 'team')}
          class="inline-flex items-center gap-1.5 rounded-md px-3.5 py-1.5 text-xs font-medium transition-colors {activeTab === 'team'
            ? 'bg-card text-foreground shadow-xs'
            : 'text-muted-foreground hover:text-foreground'}"
        >
          <Users class="size-3.5" />
          Team ({members.length})
        </button>
      </div>
    {/if}

    <div class="space-y-6">
      <!-- Profile Tab (or Onboarding Create Form) -->
      {#if st === 'none' || activeTab === 'profile'}
        <Card class="border-border/80 bg-card shadow-none">
          <form onsubmit={save}>
            <CardHeader>
              <div class="flex items-center gap-2">
                <Building2 class="size-5 text-primary" />
                <CardTitle class="text-lg">
                  {st === 'none' ? 'Create Company Profile' : 'Company Details'}
                </CardTitle>
              </div>
              <CardDescription>
                Basic organization details used across your job postings.
              </CardDescription>
            </CardHeader>

            <CardContent class="space-y-5">
              <div class="space-y-2">
                <Label for="name">Company Name *</Label>
                <Input id="name" required placeholder="Acme Technologies" bind:value={f.name} />
              </div>

              <div class="grid gap-4 sm:grid-cols-2">
                <div class="space-y-2">
                  <Label for="industry">Industry</Label>
                  <Input id="industry" placeholder="Software Engineering" bind:value={f.industry} />
                </div>

                <div class="space-y-2">
                  <Label for="location">Location</Label>
                  <Input id="location" placeholder="San Francisco, CA (or Remote)" bind:value={f.location} />
                </div>

                <div class="space-y-2 sm:col-span-2">
                  <Label for="website">Website</Label>
                  <Input id="website" type="url" placeholder="https://acme.example.com" bind:value={f.website} />
                </div>

                <div class="space-y-2 sm:col-span-2">
                  <Label for="description">Company Description</Label>
                  <Textarea
                    id="description"
                    rows={4}
                    placeholder="Tell candidates about your company mission and culture..."
                    bind:value={f.description}
                  />
                </div>
              </div>
            </CardContent>

            <CardFooter class="border-t border-border/50 bg-muted/20 px-6 py-4 flex justify-end">
              <Button type="submit" disabled={busy || !f.name.trim()}>
                {#if busy}
                  <Loader2 class="mr-2 size-4 animate-spin" />
                  Saving…
                {:else}
                  {st === 'none' ? 'Create company' : 'Save changes'}
                {/if}
              </Button>
            </CardFooter>
          </form>
        </Card>
      {/if}

      {#if st === 'ready' && activeTab === 'email'}
        <!-- Candidate Notification Sender Email Card -->
        <Card class="border-border/80 bg-card shadow-none">
            <form onsubmit={saveEmailSettings}>
              <CardHeader>
                <div class="flex items-center justify-between gap-2">
                  <div class="flex items-center gap-2">
                    <Mail class="size-5 text-primary" />
                    <CardTitle class="text-xl">Candidate Notification Email</CardTitle>
                  </div>
                  {#if emailCfg.notification_email}
                    <Badge variant="outline" class="border-emerald-200 bg-emerald-50 text-emerald-700 text-xs">
                      <CheckCircle2 class="mr-1 size-3" />
                      Configured
                    </Badge>
                  {/if}
                </div>
                <CardDescription>
                  Choose the company email address used to send shortlist &amp; rejection emails across all jobs and rankings.
                </CardDescription>
              </CardHeader>

              <CardContent class="space-y-4">
                {#if selectableMemberEmails.length > 0}
                  <div class="space-y-1.5">
                    <Label class="text-xs text-muted-foreground">Quick-select from team emails</Label>
                    <div class="flex flex-wrap gap-1.5">
                      {#each selectableMemberEmails as addr}
                        <button
                          type="button"
                          onclick={() => pickSenderEmail(addr)}
                          class={`rounded-full border px-2.5 py-1 text-xs transition-colors cursor-pointer ${
                            emailCfg.notification_email.trim().toLowerCase() === addr
                              ? 'border-primary bg-primary/10 text-primary font-medium'
                              : 'border-border bg-muted/40 text-muted-foreground hover:bg-muted hover:text-foreground'
                          }`}
                        >
                          {addr}
                        </button>
                      {/each}
                    </div>
                  </div>
                {/if}

                <div class="grid gap-4 sm:grid-cols-2">
                  <div class="space-y-1.5 sm:col-span-2">
                    <Label for="notif-email">Sender Email Address</Label>
                    <Input
                      id="notif-email"
                      type="email"
                      placeholder="hiring@yourcompany.com"
                      bind:value={emailCfg.notification_email}
                    />
                    {#if detectedProvider}
                      <p class="text-[11px] text-muted-foreground">
                        Detected {detectedProvider.label} ({detectedProvider.host}:{detectedProvider.port}).
                        {#if detectedProvider.label === 'Gmail'}
                          For direct Gmail sending, use a 16-character Google App Password below.
                        {:else if detectedProvider.label === 'Proton Mail'}
                          For direct Proton Mail sending, generate an SMTP submission token in Proton Mail Settings → IMAP/SMTP → SMTP submission.
                        {/if}
                      </p>
                    {/if}
                  </div>

                  <div class="space-y-1.5">
                    <Label for="notif-sender-name">Sender Display Name</Label>
                    <Input
                      id="notif-sender-name"
                      placeholder={`${f.name || 'Company'} Hiring Team`}
                      bind:value={emailCfg.notification_sender_name}
                    />
                  </div>

                  <div class="space-y-1.5">
                    <Label>Delivery Method</Label>
                    <Select.Root type="single" bind:value={emailCfg.notification_provider}>
                      <Select.Trigger class="w-full h-9 text-xs">
                        {emailCfg.notification_provider === 'smtp'
                          ? 'Direct Company SMTP (aiosmtplib)'
                          : emailCfg.notification_provider === 'sendpulse'
                            ? 'Platform Relay (SendPulse)'
                            : 'Auto (Company SMTP if set, else Relay)'}
                      </Select.Trigger>
                      <Select.Content>
                        <Select.Item value="auto">Auto (Company SMTP if set, else Relay)</Select.Item>
                        <Select.Item value="smtp">Direct Company SMTP (aiosmtplib)</Select.Item>
                        <Select.Item value="sendpulse">Platform Relay (SendPulse)</Select.Item>
                      </Select.Content>
                    </Select.Root>
                  </div>
                </div>

                {#if willUseSendpulseRelay}
                  <Alert class="border-amber-200 bg-amber-50/80 text-amber-900">
                    <AlertCircle class="size-4 text-amber-600" />
                    <AlertTitle class="text-xs font-semibold text-amber-900">
                      SendPulse only allows verified senders ({sendpulseVerifiedSenders.join(', ') || 'devtest@sendpulseemail.com'})
                    </AlertTitle>
                    <AlertDescription class="text-xs text-amber-800 space-y-1">
                      <p>
                        <strong>{emailCfg.notification_email}</strong> is not verified in SendPulse, so SendPulse's test plan rewrites the sender to
                        <code>{sendpulseVerifiedSenders[0] || 'devtest@sendpulseemail.com'}</code> (with <code>Reply-To: {emailCfg.notification_email}</code>).
                      </p>
                      <p>
                        To send emails <strong>directly from {emailCfg.notification_email}</strong> (no test prefix), enter your
                        {detectedProvider?.label === 'Gmail'
                          ? ' 16-character Google App Password (myaccount.google.com/apppasswords)'
                          : detectedProvider?.label === 'Proton Mail'
                            ? ' Proton SMTP submission token (Proton Mail Settings → IMAP/SMTP → SMTP submission)'
                            : ' SMTP password / App Password'} below using <strong>Direct Company SMTP</strong>.
                      </p>
                    </AlertDescription>
                  </Alert>
                {/if}

                {#if emailCfg.notification_provider !== 'sendpulse'}
                  <div class="rounded-lg border border-border bg-muted/20 p-4 space-y-3">
                    <div class="flex items-center justify-between gap-2">
                      <div class="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                        <Lock class="size-3.5 text-primary" />
                        Direct SMTP Credentials (encrypted at rest)
                      </div>
                      {#if emailCfg.smtp_password_configured}
                        <div class="flex items-center gap-2">
                          <Badge variant="outline" class="text-[11px] border-emerald-200 bg-emerald-50 text-emerald-700">
                            Password saved
                          </Badge>
                          <button
                            type="button"
                            disabled={busy}
                            onclick={clearSavedSmtpPassword}
                            class="text-[11px] text-destructive hover:underline cursor-pointer"
                          >
                            Clear
                          </button>
                        </div>
                      {/if}
                    </div>

                    <div class="grid gap-3 sm:grid-cols-3">
                      <div class="space-y-1 sm:col-span-2">
                        <Label for="smtp-host" class="text-xs">SMTP Host</Label>
                        <Input
                          id="smtp-host"
                          placeholder={detectedProvider?.host ?? 'smtp.gmail.com'}
                          bind:value={emailCfg.smtp_host}
                          class="h-8 text-xs"
                        />
                      </div>
                      <div class="space-y-1">
                        <Label for="smtp-port" class="text-xs">Port</Label>
                        <Input
                          id="smtp-port"
                          type="number"
                          min="1"
                          max="65535"
                          bind:value={emailCfg.smtp_port}
                          class="h-8 text-xs"
                        />
                      </div>
                    </div>

                    <div class="grid gap-3 sm:grid-cols-2">
                      <div class="space-y-1">
                        <Label for="smtp-user" class="text-xs">SMTP Username</Label>
                        <Input
                          id="smtp-user"
                          placeholder={emailCfg.notification_email || 'Defaults to sender email'}
                          bind:value={emailCfg.smtp_username}
                          class="h-8 text-xs"
                        />
                      </div>
                      <div class="space-y-1">
                        <Label for="smtp-pass" class="text-xs">SMTP / App Password</Label>
                        <Input
                          id="smtp-pass"
                          type="password"
                          autocomplete="new-password"
                          placeholder={emailCfg.smtp_password_configured ? '•••••••• (saved — leave blank to keep)' : 'App password'}
                          bind:value={emailCfg.smtp_password}
                          class="h-8 text-xs"
                        />
                      </div>
                    </div>

                    <div class="flex items-center gap-2 pt-0.5">
                      <Checkbox id="smtp-tls" bind:checked={emailCfg.smtp_use_tls} />
                      <Label for="smtp-tls" class="text-xs text-muted-foreground cursor-pointer">
                        Use STARTTLS / TLS encryption (recommended)
                      </Label>
                    </div>
                  </div>
                {/if}

                <div class="flex flex-col sm:flex-row items-stretch sm:items-end gap-2 pt-1 border-t border-border/60">
                  <div class="flex-1 space-y-1">
                    <Label for="test-recipient" class="text-xs text-muted-foreground">Test recipient email</Label>
                    <Input
                      id="test-recipient"
                      type="email"
                      placeholder="you@company.com"
                      bind:value={testRecipient}
                      class="h-8 text-xs"
                    />
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={testingEmail || busy || !testRecipient.trim()}
                    onclick={sendTestEmail}
                    class="h-8 text-xs shrink-0"
                  >
                    {#if testingEmail}
                      <Loader2 class="mr-1.5 size-3.5 animate-spin" />
                      Sending…
                    {:else}
                      <Send class="mr-1.5 size-3.5" />
                      Send test email
                    {/if}
                  </Button>
                </div>
              </CardContent>

              <CardFooter class="border-t border-border/50 bg-muted/20 px-6 py-3.5 flex justify-end">
                <Button type="submit" disabled={busy || data.user.role !== 'admin'}>
                  {#if busy}
                    <Loader2 class="mr-2 size-4 animate-spin" />
                    Saving…
                  {:else}
                    Save email settings
                  {/if}
                </Button>
              </CardFooter>
            </form>
          </Card>
      {/if}

      <!-- Team Tab -->
      {#if st === 'ready' && activeTab === 'team'}
        <div class="space-y-6">
          <!-- Team Members Section -->
          <Card class="border-border/80 bg-card shadow-none">
            <CardHeader>
              <div class="flex items-center gap-2">
                <Users class="size-5 text-primary" />
                <CardTitle class="text-xl">Team Members</CardTitle>
              </div>
              <CardDescription>
                Recruiters and admins who have access to this company's jobs and applicants.
              </CardDescription>
            </CardHeader>

            <CardContent class="space-y-6">
              {#if members.length === 0}
                <p class="text-sm text-muted-foreground py-2">
                  No members to display. (The member list is visible to admins).
                </p>
              {:else}
                <div class="divide-y divide-border rounded-lg border border-border">
                  {#each members as m}
                    <div class="flex items-center justify-between p-4">
                      <div class="flex items-center gap-3">
                        <div class="size-8 rounded-full bg-primary/10 text-primary flex items-center justify-center font-semibold text-xs">
                          {(s(m.name) || s(m.email)).slice(0, 2).toUpperCase()}
                        </div>
                        <div>
                          <p class="text-sm font-medium text-foreground">
                            {s(m.name) || s(m.email)}
                          </p>
                          <p class="text-xs text-muted-foreground">{s(m.email)}</p>
                        </div>
                      </div>
                      <div class="flex items-center gap-3">
                        <Badge variant="secondary" class="capitalize text-xs">
                          {s(m.role) || 'recruiter'}
                        </Badge>
                        {#if s(m.id) || s(m.user_id)}
                          <Button
                            variant="ghost"
                            size="icon"
                            disabled={busy}
                            onclick={() => remove(s(m.id) || s(m.user_id))}
                            class="text-destructive hover:bg-destructive/10"
                            title="Remove member"
                          >
                            <Trash2 class="size-4" />
                          </Button>
                        {/if}
                      </div>
                    </div>
                  {/each}
                </div>
              {/if}

              <!-- Add Member Input -->
              <div class="flex flex-col sm:flex-row gap-3 pt-2">
                <div class="flex-1 space-y-1">
                  <Input
                    type="email"
                    placeholder="colleague@company.com"
                    bind:value={email}
                  />
                </div>
                <Button
                  variant="outline"
                  disabled={busy || !email.trim()}
                  onclick={add}
                  class="shrink-0"
                >
                  <UserPlus class="mr-2 size-4" />
                  Add member
                </Button>
              </div>
            </CardContent>
          </Card>

          <!-- Admin: Create User -->
          {#if data.user.role === 'admin'}
            <Card class="border-border bg-card shadow-sm">
              <CardHeader>
                <CardTitle class="text-lg">Create User (System Admin)</CardTitle>
                <CardDescription>
                  Register a new user account directly on the platform, then invite them by email above.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div class="grid gap-3 sm:grid-cols-3">
                  <Input placeholder="Full name" bind:value={nu.name} />
                  <Input type="email" placeholder="Email" bind:value={nu.email} />
                  <Input type="password" placeholder="Temporary password" bind:value={nu.password} />
                </div>
              </CardContent>
              <CardFooter class="border-t border-border/50 bg-muted/20 px-6 py-3 flex justify-end">
                <Button
                  variant="secondary"
                  disabled={busy || !nu.name || !nu.email || !nu.password}
                  onclick={createUser}
                >
                  Create user
                </Button>
              </CardFooter>
            </Card>
          {/if}
        </div>
      {/if}
    </div>
  {/if}
</div>
