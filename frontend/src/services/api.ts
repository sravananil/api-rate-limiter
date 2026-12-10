import axios, { AxiosInstance } from 'axios';
import type {
  ApiKey,
  Health,
  Metrics,
  Subscription,
  Tier,
  Violation,
} from '../types';

export type Credentials = {
  apiKey?: string;
  adminToken?: string;
};

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

const client: AxiosInstance = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000',
  timeout: 10000,
});

function headers(credentials: Credentials = {}) {
  const result: Record<string, string> = {};
  if (credentials.apiKey) result['X-API-Key'] = credentials.apiKey;
  if (credentials.adminToken) result['X-Admin-Token'] = credentials.adminToken;
  return result;
}

async function request<T>(
  method: 'get' | 'post' | 'delete' | 'put',
  path: string,
  credentials: Credentials,
  data?: unknown,
): Promise<T> {
  try {
    const response = await client.request<T>({
      method,
      url: path,
      data,
      headers: headers(credentials),
    });
    return response.data;
  } catch (error) {
    if (axios.isAxiosError(error)) {
      const status = error.response?.status ?? 0;
      const detail =
        (error.response?.data as { detail?: string; message?: string } | undefined)
          ?.detail ??
        (error.response?.data as { message?: string } | undefined)?.message ??
        error.message;
      throw new ApiError(detail, status);
    }
    throw error;
  }
}

export const api = {
  health: () => request<Health>('get', '/health', {}),
  metrics: (credentials: Credentials) =>
    request<Metrics>('get', '/api/metrics', credentials),
  subscription: (credentials: Credentials) =>
    request<Subscription>('get', '/api/subscription', credentials),
  keys: (credentials: Credentials) =>
    request<ApiKey[]>('get', '/api/keys', credentials),
  createKey: (
    credentials: Credentials,
    payload: { owner_id: string; label?: string; tier: string; expires_at?: string },
  ) => request<ApiKey & { raw_key: string; warning: string }>('post', '/api/keys', credentials, payload),
  revokeKey: (id: number, credentials: Credentials) =>
    request<{ id: number; revoked: boolean }>('delete', `/api/keys/${id}`, credentials),
  rotateKey: (id: number, credentials: Credentials) =>
    request<ApiKey & { raw_key: string; warning: string; revoked_key_id: number }>(
      'post',
      `/api/keys/${id}/rotate`,
      credentials,
    ),
  violations: (credentials: Credentials) =>
    request<Violation[]>('get', '/api/violations?limit=50', credentials),
  tiers: () => request<Tier[]>('get', '/api/tiers', {}),
  updateTier: (
    credentials: Credentials,
    tierName: string,
    limits: { requests_limit: number; window_seconds: number },
  ) =>
    request<Tier>(
      'put',
      `/api/admin/tiers/${tierName}`,
      credentials,
      limits,
    ),
  runTestRequest: async (credentials: Credentials) => {
    const started = performance.now();
    try {
      const response = await client.request({
        method: 'post',
        url: '/api/test-rate-limit',
        headers: headers(credentials),
      });
      return {
        status: 'allowed' as const,
        remaining: Number(response.headers['x-ratelimit-remaining'] ?? 0),
        latency: performance.now() - started,
      };
    } catch (error) {
      if (axios.isAxiosError(error) && error.response?.status === 429) {
        return {
          status: 'rejected' as const,
          remaining: 0,
          latency: performance.now() - started,
        };
      }
      throw error;
    }
  },
};
