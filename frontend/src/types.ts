export type Health = {
  status: 'healthy' | 'degraded';
  redis: 'healthy' | 'unavailable';
  database: 'healthy' | 'unavailable';
  backend: 'healthy';
};

export type Metrics = {
  owner_id: string;
  identifier: string;
  tier: string;
  allowed_requests: number;
  rejected_requests: number;
  total_requests: number;
  requests_made: number;
  remaining: number;
  requests_limit: number;
  window_seconds: number;
  time_until_reset: number;
};

export type Subscription = {
  owner_id: string;
  tier: string;
  requests_limit: number;
  window_seconds: number;
  requests_made: number;
  time_until_reset: number;
  usage_available: boolean;
};

export type ApiKey = {
  id: number;
  owner_id?: string;
  label: string | null;
  tier: string;
  is_active: boolean;
  created_at: string;
  expires_at: string | null;
  revoked_at: string | null;
};

export type Violation = {
  id: number;
  timestamp: string;
  endpoint: string;
  tier: string;
  request_count: number;
  limit_exceeded: number;
  ip_address: string | null;
  user_agent: string | null;
};

export type Tier = {
  tier_name: string;
  requests_limit: number;
  window_seconds: number;
  description: string | null;
};

export type LoadResult = {
  request: number;
  status: 'allowed' | 'rejected';
  remaining: number;
  latency: number;
  timestamp: string;
};
