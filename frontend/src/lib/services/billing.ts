import { api } from './api-client';

export interface CostBreakdownItem {
  label: string;
  usd_per_candidate: number;
  detail: string;
}

export interface SubscriptionPlanInfo {
  id: 'starter' | 'growth' | 'scale';
  name: string;
  tagline: string;
  price_monthly_usd: number;
  price_cents: number;
  monthly_candidate_limit: number;
  max_active_jobs: number | null;
  max_team_members: number | null;
  effective_cost_per_candidate_usd: number;
  recommended: boolean;
  features: string[];
}

export interface BillingPlansResponse {
  currency: string;
  stripe_configured: boolean;
  dummy_payment_mode?: boolean;
  stripe_publishable_key: string | null;
  estimated_direct_api_cost_per_candidate_usd: number;
  estimated_total_cogs_per_candidate_usd: number;
  cost_breakdown: CostBreakdownItem[];
  plans: SubscriptionPlanInfo[];
}

export interface BillingStatusResponse {
  ai_access_mode: 'subscription' | 'byok';
  subscription_tier: string;
  subscription_status: string;
  monthly_candidate_limit: number;
  monthly_candidates_used: number;
  subscription_current_period_end: string | null;
  stripe_configured: boolean;
  dummy_payment_mode?: boolean;
  has_stripe_customer: boolean;
  byok_provider: 'openai' | 'google' | 'anthropic' | null;
  byok_model: string | null;
  byok_api_key_configured: boolean;
  byok_api_key_masked: string | null;
  ready_for_ai: boolean;
  status_summary: string;
}

export interface BillingModeUpdateInput {
  ai_access_mode: 'subscription' | 'byok';
  byok_provider?: 'openai' | 'google' | 'anthropic' | null;
  byok_model?: string | null;
  byok_api_key?: string | null;
  clear_byok_api_key?: boolean;
}

export interface CheckoutSessionResponse {
  checkout_url: string;
  session_id: string;
  plan_id: string;
  price_monthly_usd: number;
  simulated?: boolean;
  billing_status?: BillingStatusResponse;
}

export const getBillingPlans = () => api<BillingPlansResponse>('/billing/plans');

export const getBillingStatus = () => api<BillingStatusResponse>('/billing/status');

export const updateBillingMode = (body: BillingModeUpdateInput) =>
  api<BillingStatusResponse>('/billing/mode', {
    method: 'PUT',
    body: JSON.stringify(body)
  });

export const createCheckoutSession = (plan_id: 'starter' | 'growth' | 'scale') => {
  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  return api<CheckoutSessionResponse>('/billing/checkout', {
    method: 'POST',
    body: JSON.stringify({
      plan_id,
      success_url: origin ? `${origin}/billing?checkout=success&session_id={CHECKOUT_SESSION_ID}` : undefined,
      cancel_url: origin ? `${origin}/billing?checkout=canceled` : undefined
    })
  });
};

export const confirmCheckoutSession = (session_id: string) =>
  api<BillingStatusResponse>('/billing/checkout/confirm', {
    method: 'POST',
    body: JSON.stringify({ session_id })
  });

export const createBillingPortal = () =>
  api<{ portal_url: string }>('/billing/portal', {
    method: 'POST'
  });

export const cancelSubscription = () =>
  api<BillingStatusResponse>('/billing/cancel', {
    method: 'POST'
  });
