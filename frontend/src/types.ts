export type DomainTone = "personal" | "business" | "research" | "general" | "system"

export type HealthResponse = {
  status: string
  service: string
  version: string
  environment: string
}

export type AgentStatistics = {
  total_requests: number
  successful_requests: number
  failed_requests: number
  avg_response_time_ms: number | null
  total_tokens_used: number
  last_activity: string | null
}

export type AgentSummary = {
  agent_id: string
  agent_type: string
  status: string
  capabilities: string[]
  statistics: AgentStatistics
}

export type AgentListResponse = {
  agents: AgentSummary[]
}

export type AgentConfiguration = {
  memory_namespace: string
  autonomy_level: string
  max_actions_per_session: number
}

export type AgentDetail = {
  agent_id: string
  agent_type: string
  version: string
  status: string
  lifecycle_phase: string
  capabilities: string[]
  configuration: AgentConfiguration
  statistics: AgentStatistics
}

export type AgentStatus = {
  agent_id: string
  status: string
  lifecycle_phase: string
  health: string
  last_request_time: string | null
  last_response_time_ms: number | null
  error_count_5min: number
  error_count_1hr: number
}

export type ChatRequest = {
  message: string
  session_id?: string
  agent_id?: string
}

export type ChatResponse = {
  response: string
  agent_id: string
  session_id: string
  usage: Record<string, number>
}

export type MemoryStoreRequest = {
  content: string
  domain: string
  metadata: Record<string, string>
  importance: number
}

export type MemoryStoreResponse = {
  id: string
  namespace: string
}

export type MemorySearchRequest = {
  query: string
  domain?: string
  limit?: number
  min_importance?: number
}

export type MemoryEntry = {
  id: string
  content: string
  domain: string
  namespace: string
  importance: number
  relevance_score: number
  created_at: string
  updated_at: string
  metadata: Record<string, unknown>
}

export type ScheduleStatus = {
  job_id: string
  name: string
  task_type: string
  customer_id: string
  schedule_type: string
  category: string
  status: string
  celery_task_id: string | null
  scheduled_at: string
  started_at: string | null
  finished_at: string | null
  next_run_at: string | null
  result: unknown
  error: string | null
  attempt: number
  enabled: boolean
}

export type ScheduleListResponse = {
  jobs: ScheduleStatus[]
  total: number
  limit: number
  offset: number
}

export type ScheduleStats = {
  total: number
  by_status: Record<string, number>
  by_category: Record<string, number>
  by_schedule_type: Record<string, number>
}

export type AuthUser = {
  id: string
  email: string
  display_name: string | null
  customer_id: string
  is_active: boolean
  is_admin: boolean
  roles: string[]
}

export type AuthSession = {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
  refresh_expires_in: number
  user: AuthUser
}

export type LoginInput = {
  email: string
  password: string
  customer_id?: string
}

export type RegisterInput = {
  email: string
  password: string
  display_name?: string
  customer_id?: string
}

export type CreateScheduleInput = {
  task: string
  name?: string
  schedule_type: "cron" | "interval" | "one_time"
  cron?: string
  interval_seconds?: number
  run_at?: string
  timezone?: string
  agent_id?: string
  category?: "maintenance" | "monitoring" | "proactive" | "reporting" | "custom"
  parameters?: Record<string, unknown>
  max_attempts?: number
  timeout_seconds?: number
  enabled?: boolean
}

export type CancelScheduleResponse = {
  job_id: string
  cancelled: boolean
}

export type AppSettings = {
  apiBaseUrl: string
  authToken: string
  authRefreshToken: string
  authUser: AuthUser | null
  defaultMemoryDomain: string
  defaultScheduleTimezone: string
  rememberSession: boolean
  reducedMotion: boolean
}

export type ActivityEvent = {
  id: string
  kind: "chat" | "memory" | "schedule" | "system"
  title: string
  description: string
  tone: DomainTone
  badge: string
  at: string
  href?: string
}

export type ChatMessage = {
  id: string
  role: "user" | "assistant"
  content: string
  at: string
  agentId?: string
  sessionId: string
}

export type ScheduleDraft = {
  jobId: string
  task: string
  agentId: string
  createdAt: string
}

export type JwtPayload = {
  sub?: string
  cid?: string
  exp?: number
  iat?: number
  roles?: string[]
}
