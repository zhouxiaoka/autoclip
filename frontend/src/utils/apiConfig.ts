/**
 * API 配置管理器
 * 处理动态后端地址和端口配置
 */

export interface BackendServiceStatus {
  is_running?: boolean;
  port?: number;
  pid?: number | null;
  start_time?: number | null;
  crashed?: boolean;
  last_error?: string | null;
  error?: string | null;
}

export function isBackendCrashedStatus(status: BackendServiceStatus | null | undefined): boolean {
  if (!status || status.is_running) return false;
  return Boolean(status.crashed || status.last_error || status.error);
}

function extractCrashReason(payload: unknown): string | undefined {
  if (typeof payload === 'string' && payload.trim()) return payload.trim();
  if (payload && typeof payload === 'object') {
    const obj = payload as Record<string, unknown>;
    for (const key of ['last_error', 'error', 'message']) {
      if (typeof obj[key] === 'string' && (obj[key] as string).trim()) {
        return (obj[key] as string).trim();
      }
    }
  }
  return undefined;
}

interface ApiConfig {
  baseUrl: string;
  port: number;
  isReady: boolean;
  crashed: boolean;
  lastError?: string;
}

class ApiConfigManager {
  private static instance: ApiConfigManager;
  private config: ApiConfig = {
    baseUrl: '/api/v1',
    port: 0,
    isReady: false,
    crashed: false,
  };
  private listeners: Array<(config: ApiConfig) => void> = [];

  private constructor() {
    this.initializeConfig();
  }

  static getInstance(): ApiConfigManager {
    if (!ApiConfigManager.instance) {
      ApiConfigManager.instance = new ApiConfigManager();
    }
    return ApiConfigManager.instance;
  }

  private isTauriRuntime(): boolean {
    return typeof window !== 'undefined' && Boolean((window as any).__TAURI__ || (window as any).__TAURI_INTERNALS__);
  }

  private async initializeConfig() {
    // 检查是否在 Tauri 环境中
    if (this.isTauriRuntime()) {
      try {
        // 监听后端启动/崩溃事件
        const { listen } = await import('@tauri-apps/api/event');

        await listen('backend-started', (event: any) => {
          const backendStatus = event.payload;
          if (backendStatus && backendStatus.port) {
            this.updateFromPort(backendStatus.port);
          }
        });

        await listen('backend-crashed', (event: any) => {
          this.markCrashed(extractCrashReason(event?.payload));
        });

        await this.syncServiceStatus();

        // 尝试从全局变量获取配置
        if (!this.config.isReady && !this.config.crashed && (window as any).__BACKEND_BASE__) {
          this.updateConfig({
            baseUrl: (window as any).__BACKEND_BASE__,
            port: this.extractPortFromUrl((window as any).__BACKEND_BASE__),
            isReady: true,
            crashed: false,
            lastError: undefined,
          });
        }
      } catch (error) {
        console.warn('无法初始化 Tauri 事件监听:', error);
      }
    }
  }

  /** Query current sidecar status from Tauri so early boot crashes are never missed. */
  async syncServiceStatus(): Promise<BackendServiceStatus | null> {
    if (!this.isTauriRuntime()) return null;
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const backendStatus = await invoke('get_service_status') as BackendServiceStatus | null;
      if (backendStatus?.is_running && backendStatus?.port) {
        this.updateFromPort(backendStatus.port);
      } else if (isBackendCrashedStatus(backendStatus)) {
        this.markCrashed(backendStatus?.last_error || backendStatus?.error || undefined);
      }
      return backendStatus ?? null;
    } catch (error) {
      console.warn('同步后端状态失败:', error);
      return null;
    }
  }

  markCrashed(reason?: string) {
    this.updateConfig({
      isReady: false,
      crashed: true,
      lastError: reason,
    });
  }

  private updateFromPort(port: number) {
    this.updateConfig({
      baseUrl: `http://127.0.0.1:${port}/api/v1`,
      port,
      isReady: true,
      crashed: false,
      lastError: undefined,
    });
  }

  private extractPortFromUrl(url: string): number {
    const match = url.match(/:(\d+)/);
    return match ? parseInt(match[1], 10) : 0;
  }

  private updateConfig(newConfig: Partial<ApiConfig>) {
    this.config = { ...this.config, ...newConfig };
    this.notifyListeners();
  }

  private notifyListeners() {
    // waitForReady 的监听器会在回调里把自己移除；直接 forEach 原数组会跳过后一个监听器，
    // 导致冷启动时排队的第 2、4… 个请求要等 30s 超时才发出（设置页打开慢就是这个原因）
    [...this.listeners].forEach(listener => listener(this.config));
  }

  /**
   * 获取当前 API 配置
   */
  getConfig(): ApiConfig {
    return { ...this.config };
  }

  /**
   * 获取 API 基础 URL
   */
  getBaseUrl(): string {
    return this.config.baseUrl;
  }

  /**
   * 检查 API 是否就绪
   */
  isReady(): boolean {
    return this.config.isReady;
  }

  /**
   * 检查后端是否处于崩溃态
   */
  isCrashed(): boolean {
    return this.config.crashed;
  }

  getLastError(): string | undefined {
    return this.config.lastError;
  }

  /**
   * 添加配置变化监听器
   */
  addListener(listener: (config: ApiConfig) => void): () => void {
    this.listeners.push(listener);
    return () => {
      const index = this.listeners.indexOf(listener);
      if (index > -1) {
        this.listeners.splice(index, 1);
      }
    };
  }

  /**
   * 等待 API 就绪
   */
  async waitForReady(timeout: number = 30000, signal?: AbortSignal): Promise<boolean> {
    if (this.isReady()) {
      return true;
    }
    if (signal?.aborted) return false;

    return new Promise((resolve) => {
      const done = (ready: boolean) => {
        clearTimeout(timeoutId);
        removeListener();
        signal?.removeEventListener('abort', onAbort);
        resolve(ready);
      };
      const onAbort = () => done(false);
      const timeoutId = setTimeout(() => done(false), timeout);
      const removeListener = this.addListener((config) => {
        if (config.isReady) done(true);
      });
      signal?.addEventListener('abort', onAbort, { once: true });
    });
  }

  /**
   * 构建完整的 API URL
   */
  buildUrl(path: string): string {
    const normalizedPath = path.startsWith('/') ? path : `/${path}`;
    return `${this.config.baseUrl}${normalizedPath}`;
  }
}

// 导出单例实例
export const apiConfigManager = ApiConfigManager.getInstance();

// 导出便捷函数
export const isApiReady = () => apiConfigManager.isReady();
export const waitForApiReady = (timeout?: number) => apiConfigManager.waitForReady(timeout);
export const buildApiUrl = (path: string) => apiConfigManager.buildUrl(path);
