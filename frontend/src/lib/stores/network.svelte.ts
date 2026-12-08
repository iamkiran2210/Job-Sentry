import { health, registerConnectivityHook } from '$lib/services/api-client';
import { toast } from './toast.svelte';

type ReconnectListener = () => void;

class NetworkStore {
  online = $state(typeof navigator !== 'undefined' ? navigator.onLine : true);
  serverReachable = $state(true);
  checking = $state(false);
  lastReconnectedAt = $state(0);

  private listeners = new Set<ReconnectListener>();
  private heartbeat: ReturnType<typeof setInterval> | null = null;
  private initialized = false;
  private offlineNotified = false;

  get isConnected(): boolean {
    return this.online && this.serverReachable;
  }

  init() {
    if (this.initialized || typeof window === 'undefined') return;
    this.initialized = true;
    this.online = navigator.onLine;
    registerConnectivityHook({
      onReachable: () => this.markReachable(),
      onUnreachable: () => this.markUnreachable()
    });

    window.addEventListener('offline', () => {
      this.online = false;
      this.serverReachable = false;
      this.startHeartbeat();
      if (!this.offlineNotified) {
        this.offlineNotified = true;
        toast.warning(
          'Internet connection lost',
          'In-progress tasks are paused and will automatically resume when you reconnect.'
        );
      }
    });

    window.addEventListener('online', () => {
      this.online = true;
      void this.checkNow(true);
    });
  }

  onReconnect(fn: ReconnectListener): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  markUnreachable() {
    this.init();
    const wasConnected = this.isConnected;
    this.serverReachable = false;
    if (typeof navigator !== 'undefined' && !navigator.onLine) {
      this.online = false;
    }
    this.startHeartbeat();
    if (wasConnected && !this.offlineNotified) {
      this.offlineNotified = true;
      toast.warning(
        'Connection interrupted',
        'Unable to reach the server. Waiting for connection to resume automatically.'
      );
    }
  }

  markReachable() {
    this.init();
    const wasDown = !this.online || !this.serverReachable;
    this.online = true;
    this.serverReachable = true;
    this.stopHeartbeat();
    if (wasDown) {
      this.offlineNotified = false;
      this.lastReconnectedAt = Date.now();
      toast.success('Connection restored', 'Back online — resuming any paused tasks automatically.');
      for (const fn of this.listeners) {
        try {
          fn();
        } catch {
          /* ignore listener errors */
        }
      }
    }
  }

  async checkNow(silent = false): Promise<boolean> {
    this.init();
    if (this.checking) return this.isConnected;
    if (typeof navigator !== 'undefined' && !navigator.onLine) {
      this.online = false;
      this.serverReachable = false;
      if (!silent) {
        toast.warning('Still offline', 'Check your internet connection and try again.');
      }
      return false;
    }
    this.checking = true;
    try {
      const ok = await health('/health');
      if (ok) {
        this.markReachable();
        return true;
      }
      this.serverReachable = false;
      this.startHeartbeat();
      if (!silent) {
        toast.warning('Server unreachable', 'Still waiting for server connection…');
      }
      return false;
    } finally {
      this.checking = false;
    }
  }

  private startHeartbeat() {
    if (this.heartbeat || typeof window === 'undefined') return;
    this.heartbeat = setInterval(() => {
      if (typeof navigator !== 'undefined' && !navigator.onLine) return;
      void this.checkNow(true);
    }, 4500);
  }

  private stopHeartbeat() {
    if (this.heartbeat) {
      clearInterval(this.heartbeat);
      this.heartbeat = null;
    }
  }
}

export const networkStatus = new NetworkStore();
