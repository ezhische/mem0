export interface Memory {
  id: string;
  memory: string;
  user_id?: string;
  agent_id?: string;
  run_id?: string;
  metadata?: Record<string, unknown> & { categories?: string[] };
  created_at?: string;
  updated_at?: string;
}

export interface ApiKey {
  id: string;
  label: string;
  key_prefix: string;
  created_at: string;
  last_used_at: string | null;
}

export interface ApiKeyCreateResponse {
  id: string;
  label: string;
  key: string;
  key_prefix: string;
  created_at: string;
}

export interface ApiRequestLog {
  id: string;
  created_at: string;
  method: string;
  path: string;
  status_code: number;
  latency_ms: number;
  auth_type: string;
}

export type EntityType = "user" | "agent" | "run";

export interface Entity {
  id: string;
  type: EntityType;
  total_memories: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface AnalyticsSummary {
  total_requests: number;
  error_requests: number;
  success_rate: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  total_memories: number;
  unique_users: number;
  unique_agents: number;
  unique_runs: number;
}

export interface DailyOperationPoint {
  date: string;
  total: number;
  errors: number;
  avg_latency_ms: number;
}

export interface DailyMemoryPoint {
  date: string;
  count: number;
}

export interface EndpointMetric {
  method: string;
  path: string;
  count: number;
  errors: number;
  avg_latency_ms: number;
}

export interface BreakdownItem {
  label: string;
  count: number;
}

export interface TopEntityMetric {
  type: EntityType;
  id: string;
  total_memories: number;
}

export interface AnalyticsResponse {
  days: number;
  scope: "all" | "api_keys";
  summary: AnalyticsSummary;
  operations_by_day: DailyOperationPoint[];
  memories_by_day: DailyMemoryPoint[];
  top_endpoints: EndpointMetric[];
  status_breakdown: BreakdownItem[];
  auth_breakdown: BreakdownItem[];
  top_entities: TopEntityMetric[];
}

export interface ExportJsonPayload {
  exported_at: string;
  total: number;
  filters: Record<string, string>;
  memories: Array<{
    id: string;
    memory: string;
    user_id: string;
    agent_id: string;
    run_id: string;
    metadata: Record<string, unknown>;
    expiration_date: string;
    created_at: string;
    updated_at: string;
  }>;
}

export interface CategorySummary {
  name: string;
  description: string;
  count: number;
}

export interface DiscoveredCategory {
  name: string;
  count: number;
}

export interface CategoriesResponse {
  auto_categorize: boolean;
  categories: CategorySummary[];
  discovered_categories: DiscoveredCategory[];
  uncategorized_count: number;
  total_memories: number;
}

export interface ClassifyResponse {
  processed: number;
  updated: number;
  skipped: number;
}
