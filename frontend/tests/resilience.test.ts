import { afterEach, describe, expect, it, vi } from 'vitest';
import { toast as sonnerToast } from 'svelte-sonner';
import { networkStatus } from '$lib/stores/network.svelte';
import { pipelineProgress } from '$lib/stores/pipeline-progress.svelte';
import { toast } from '$lib/stores/toast.svelte';
import { health } from '$lib/services/api-client';

describe('production resilience: connectivity, retry, and notifications', () => {
  afterEach(() => {
    pipelineProgress.clearAll();
    networkStatus.markReachable();
    vi.restoreAllMocks();
  });

  it('tracks offline/unreachable transitions and notifies reconnect listeners', () => {
    const onReconnect = vi.fn();
    const unsub = networkStatus.onReconnect(onReconnect);

    networkStatus.markReachable();
    expect(networkStatus.isConnected).toBe(true);

    networkStatus.markUnreachable();
    expect(networkStatus.isConnected).toBe(false);
    expect(networkStatus.serverReachable).toBe(false);

    networkStatus.markReachable();
    expect(networkStatus.isConnected).toBe(true);
    expect(onReconnect).toHaveBeenCalledTimes(1);

    unsub();
  });

  it('transitions ranking pipeline to waiting_connection and preserves retryPayload', () => {
    const id = pipelineProgress.start({
      jobId: 'job-net-1',
      jobName: 'Staff SRE',
      kind: 'rank',
      stage: 'ranking',
      detail: 'Scoring 5 candidates…',
      progress: 55,
      retryPayload: {
        type: 'rank',
        jobId: 'job-net-1',
        options: {}
      }
    });

    pipelineProgress.pauseForConnection(id, 'Connection lost — will retry automatically once back online.');

    expect(pipelineProgress.tasks).toHaveLength(1);
    expect(pipelineProgress.tasks[0].stage).toBe('waiting_connection');
    expect(pipelineProgress.tasks[0].retryPayload?.type).toBe('rank');
    if (pipelineProgress.tasks[0].retryPayload?.type === 'rank') {
      expect(pipelineProgress.tasks[0].retryPayload.jobId).toBe('job-net-1');
    }
  });

  it('deduplicates identical toasts emitted rapidly during transient network glitches', () => {
    const warnSpy = vi.spyOn(sonnerToast, 'warning').mockReturnValue('toast-1');
    const uniqueTitle = `Connection interrupted ${Date.now()}`;

    toast.warning(uniqueTitle, 'Unable to reach the server.');
    toast.warning(uniqueTitle, 'Unable to reach the server.');
    toast.warning(uniqueTitle, 'Unable to reach the server.');

    expect(warnSpy).toHaveBeenCalledTimes(1);
  });

  it('health() returns false cleanly when fetch rejects or times out and true on 200', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(new TypeError('Failed to fetch'));
    await expect(health('/health', 200)).resolves.toBe(false);

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ status: 'ok' }), { status: 200 })
    );
    await expect(health('/health', 200)).resolves.toBe(true);
  });
});
