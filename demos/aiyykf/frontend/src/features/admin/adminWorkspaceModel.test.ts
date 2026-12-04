import { describe, expect, it } from 'vitest';
import { nextVersion, taskLabel, feedbackLabel, validAccount, formatCents, defaultAdminPath, policyStatus, businessTime } from './adminWorkspaceModel';

describe('maintenance business projection', () => {
  it('increments a numeric version without inventing an ID', () => {
    expect(nextVersion('2.1')).toBe('2.2');
    expect(nextVersion('v3.2')).toBe('v3.3');
    expect(nextVersion('v1.2.9')).toBe('v1.2.10');
    expect(nextVersion('')).toBe('1.0');
  });
  it('does not call a ready candidate active', () => {
    expect(taskLabel('ready')).toBe('待确认切换');
    expect(taskLabel('activated')).toBe('已启用');
    expect(taskLabel('interrupted')).toBe('已中断');
  });
  it('shows four business feedback states', () => {
    expect(feedbackLabel('resolved')).toBe('已解决');
    expect(feedbackLabel('pending')).toBe('待处理');
  });
  it('keeps real zero and integer cents distinct from missing', () => {
    expect(formatCents(0)).toBe('0.00 元');
    expect(formatCents(1200)).toBe('12.00 元');
    expect(formatCents(null)).toBe('未知');
  });
  it('requires a password only for new accounts', () => {
    expect(validAccount('worker', '', true)).toBe(false);
    expect(validAccount('worker', '', false)).toBe(true);
  });
  it('chooses an authorized task as the admin landing', () => {
    expect(defaultAdminPath(['edit_documents'])).toBe('/admin/documents');
    expect(defaultAdminPath(['manage_identities'])).toBe('/admin/settings');
    expect(defaultAdminPath(['publish_config'])).toBe('/admin/data');
  });
  it('distinguishes retired, future and expired policy states', () => {
    expect(policyStatus('retired','2026-01-01/9999-12-31','2026-11-23')).toBe('已下线');
    expect(policyStatus('active','2027-01-01/9999-12-31','2026-11-23')).toBe('待生效');
    expect(policyStatus('active','2025-01-01/2025-12-31','2026-11-23')).toBe('已失效');
  });
  it('shows UTC task timestamps in Shanghai business time without fabricating missing dates', () => {
    expect(businessTime('2026-11-23 16:00:00')).toBe('2026/11/24 00:00:00');
    expect(businessTime(null)).toBe('未知');
  });
});
