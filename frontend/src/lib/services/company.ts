import { api } from './api-client';
import { toList } from './jobs';
import { invalidateSessionCache } from './auth';

export interface CompanyInput { name: string; industry?: string | null; website?: string | null; description?: string | null; location?: string | null }
export interface CompanyEmailSettingsInput {
  notification_email?: string | null;
  notification_sender_name?: string | null;
  notification_provider: 'auto' | 'smtp' | 'sendpulse';
  smtp_host?: string | null;
  smtp_port?: number | null;
  smtp_username?: string | null;
  smtp_password?: string | null;
  clear_smtp_password?: boolean;
  smtp_use_tls?: boolean;
}
export const getCompany = () => api<Record<string, unknown>>('/companies/me');
export const createCompany = async (b: CompanyInput) => {
  const res = await api<unknown>('/companies', { method: 'POST', body: JSON.stringify(b) });
  invalidateSessionCache();
  return res;
};
export const updateCompany = async (b: Partial<CompanyInput>) => {
  const res = await api<unknown>('/companies/me', { method: 'PUT', body: JSON.stringify(b) });
  invalidateSessionCache();
  return res;
};
export const getCompanyEmailStatus = () =>
  api<{
    sendpulse_configured: boolean;
    sendpulse_verified_senders: string[];
    selected_email: string | null;
    selected_email_verified_in_sendpulse: boolean;
    company_smtp_ready: boolean;
  }>('/companies/me/email-settings/status');
export const updateCompanyEmailSettings = (b: CompanyEmailSettingsInput) =>
  api<Record<string, unknown>>('/companies/me/email-settings', { method: 'PUT', body: JSON.stringify(b) });
export const testCompanyEmailSettings = (b: { test_recipient?: string | null; outcome?: 'shortlisted' | 'rejected' } = {}) =>
  api<{
    delivered: boolean;
    channel: string;
    reason: string;
    sender?: string | null;
    reply_to?: string | null;
    recipient?: string | null;
    subject: string;
  }>('/companies/me/email-settings/test', { method: 'POST', body: JSON.stringify(b) });
export const listMembers = async () => toList<Record<string, unknown>>(await api<unknown>('/companies/me/members'), ['items', 'members']);
export const addMember = (email: string) => api<unknown>('/companies/me/members', { method: 'POST', body: JSON.stringify({ email }) });
export const removeMember = (id: string) => api<unknown>(`/companies/me/members/${id}`, { method: 'DELETE' });
/** Data Explorer only: removes all non-admin team members while preserving company administrators. */
export const removeAllMembers = () => api<Record<string, unknown>>('/companies/me/members', { method: 'DELETE' });
