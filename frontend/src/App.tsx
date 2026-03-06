import { useEffect, useMemo, useState, type Dispatch, type FormEvent, type SetStateAction } from "react"
import {
  Activity,
  ArrowUpRight,
  Bell,
  Bot,
  BrainCircuit,
  CheckCheck,
  CalendarClock,
  CheckCircle2,
  ChevronRight,
  Clock3,
  Command,
  Database,
  KeyRound,
  Gauge,
  LayoutDashboard,
  LoaderCircle,
  LogIn,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Trash2,
  UserPlus,
} from "lucide-react"
import type { LucideIcon } from "lucide-react"
import {
  Navigate,
  NavLink,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { ApiError, api } from "./lib/api"
import {
  DOMAIN_LABELS,
  classForTone,
  domainFromAgentId,
  formatDateTime,
  formatRelativeTime,
  parseJwtPayload,
  shortenText,
  titleize,
} from "./lib/format"
import { getTaskOption, TASK_OPTIONS } from "./lib/tasks"
import { createId, usePersistentState } from "./lib/storage"
import type {
  ActivityEvent,
  AgentSummary,
  AppSettings,
  AuthSession,
  ChatMessage,
  CreateScheduleInput,
  DomainTone,
  LoginInput,
  MemoryStoreRequest,
  RegisterInput,
  ScheduleDraft,
  ScheduleStatus,
} from "./types"

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://10.123.220.62:8000"
const EMPTY_AGENTS: AgentSummary[] = []
const EMPTY_JOBS: ScheduleStatus[] = []

const DEFAULT_SETTINGS: AppSettings = {
  apiBaseUrl: API_BASE_URL,
  authToken: "",
  authRefreshToken: "",
  authUser: null,
  defaultMemoryDomain: "general",
  defaultScheduleTimezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  rememberSession: true,
  reducedMotion:
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches,
}

const DEFAULT_ACTIVITIES: ActivityEvent[] = [
  {
    id: "activity-welcome",
    kind: "system",
    title: "Frontend shell ready for live backend data",
    description: "Paste a valid JWT in Settings to unlock chat, memory, agents, and schedules.",
    tone: "system",
    badge: "Setup",
    at: new Date().toISOString(),
    href: "/settings",
  },
]

const AGENT_FALLBACKS: Record<string, { summary: string; tone: DomainTone; initials: string }> = {
  "personal-agent": {
    summary: "Life logistics, habits, and daily planning.",
    tone: "personal",
    initials: "P",
  },
  "business-agent": {
    summary: "Financial tracking, reporting, and project support.",
    tone: "business",
    initials: "B",
  },
  "research-agent": {
    summary: "Research synthesis and knowledge discovery.",
    tone: "research",
    initials: "R",
  },
}

const NAV_ITEMS: Array<{ to: string; label: string; icon: LucideIcon; exact?: boolean }> = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, exact: true },
  { to: "/agents", label: "Agents", icon: Bot },
  { to: "/knowledge", label: "Knowledge", icon: Search },
  { to: "/schedules", label: "Schedules", icon: CalendarClock },
  { to: "/settings", label: "Settings", icon: Settings2 },
]

function App() {
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()
  const [settings, setSettings] = usePersistentState<AppSettings>("mindyarn.settings", DEFAULT_SETTINGS)
  const [activityLog, setActivityLog] = usePersistentState<ActivityEvent[]>("mindyarn.activities", DEFAULT_ACTIVITIES)
  const [chatHistory, setChatHistory] = usePersistentState<ChatMessage[]>("mindyarn.chat", [])
  const [scheduleDrafts, setScheduleDrafts] = usePersistentState<ScheduleDraft[]>("mindyarn.schedule-drafts", [])
  const [authNotice, setAuthNotice] = useState<{ tone: "neutral" | "danger" | "success"; message: string } | null>(null)
  const [storedSessionId, setStoredSessionId] = usePersistentState<string>(
    "mindyarn.session-id",
    createId("session"),
  )
  const [volatileSessionId] = useState(() => createId("session"))

  const token = (settings.authToken ?? "").trim()
  const refreshToken = (settings.authRefreshToken ?? "").trim()
  const hasToken = token.length > 0
  const sessionId = settings.rememberSession ? storedSessionId : volatileSessionId
  const jwtPayload = useMemo(() => parseJwtPayload(token), [token])

  const applyAuthSession = (session: AuthSession) => {
    setSettings((current) => ({
      ...current,
      authToken: session.access_token,
      authRefreshToken: session.refresh_token,
      authUser: session.user,
    }))
  }

  const clearAuthSession = () => {
    setSettings((current) => ({
      ...current,
      authToken: "",
      authRefreshToken: "",
      authUser: null,
    }))
  }

  const appendActivity = (event: Omit<ActivityEvent, "id">) => {
    setActivityLog((current) => [
      {
        ...event,
        id: createId("activity"),
      },
      ...current,
    ].slice(0, 24))
  }

  const healthQuery = useQuery({
    queryKey: ["health", settings.apiBaseUrl],
    queryFn: () => api.getHealth(settings.apiBaseUrl),
    refetchInterval: 60_000,
  })

  const agentsQuery = useQuery({
    queryKey: ["agents", settings.apiBaseUrl, token],
    queryFn: () => api.listAgents(settings.apiBaseUrl, token),
    enabled: hasToken,
  })

  const schedulesQuery = useQuery({
    queryKey: ["schedules", settings.apiBaseUrl, token],
    queryFn: () => api.listSchedules(settings.apiBaseUrl, token, 12),
    enabled: hasToken,
  })

  const scheduleStatsQuery = useQuery({
    queryKey: ["schedule-stats", settings.apiBaseUrl, token],
    queryFn: () => api.getScheduleStats(settings.apiBaseUrl, token),
    enabled: hasToken,
  })

  const storeMemoryMutation = useMutation({
    mutationFn: (payload: MemoryStoreRequest) => api.storeMemory(settings.apiBaseUrl, token, payload),
  })

  const meQuery = useQuery({
    queryKey: ["auth-me", settings.apiBaseUrl, token],
    queryFn: () => api.me(settings.apiBaseUrl, token),
    enabled: hasToken,
    retry: false,
  })

  const loginMutation = useMutation({
    mutationFn: (payload: LoginInput) => api.login(settings.apiBaseUrl, payload),
    onMutate: () => setAuthNotice(null),
    onSuccess: (session) => {
      applyAuthSession(session)
      setAuthNotice({
        tone: "success",
        message: `Signed in as ${session.user.email}.`,
      })
      appendActivity({
        kind: "system",
        title: "Signed in",
        description: `${session.user.email} is connected to ${session.user.customer_id}.`,
        tone: "system",
        badge: "Auth",
        at: new Date().toISOString(),
        href: "/settings",
      })
    },
  })

  const registerMutation = useMutation({
    mutationFn: (payload: RegisterInput) => api.register(settings.apiBaseUrl, payload),
    onMutate: () => setAuthNotice(null),
    onSuccess: (session) => {
      applyAuthSession(session)
      setAuthNotice({
        tone: "success",
        message: `Account created for ${session.user.email}. You are now signed in.`,
      })
      appendActivity({
        kind: "system",
        title: "Account created",
        description: `${session.user.email} joined ${session.user.customer_id}.`,
        tone: "system",
        badge: "Auth",
        at: new Date().toISOString(),
        href: "/settings",
      })
    },
  })

  const refreshMutation = useMutation({
    mutationFn: () => api.refresh(settings.apiBaseUrl, refreshToken),
    onMutate: () => setAuthNotice(null),
    onSuccess: (session) => {
      applyAuthSession(session)
      setAuthNotice({
        tone: "neutral",
        message: `Session refreshed for ${session.user.email}.`,
      })
    },
  })

  const logoutMutation = useMutation({
    mutationFn: () => api.logout(settings.apiBaseUrl, token, refreshToken || undefined),
    onMutate: () => setAuthNotice(null),
    onSuccess: () => {
      clearAuthSession()
      queryClient.clear()
      setAuthNotice({
        tone: "neutral",
        message: "Signed out and cleared the local session.",
      })
    },
  })

  const chatMutation = useMutation({
    mutationFn: (message: string) =>
      api.sendChat(settings.apiBaseUrl, token, {
        message,
        session_id: sessionId,
      }),
  })

  const createScheduleMutation = useMutation({
    mutationFn: (payload: CreateScheduleInput) => api.createSchedule(settings.apiBaseUrl, token, payload),
  })

  const cancelScheduleMutation = useMutation({
    mutationFn: (jobId: string) => api.cancelSchedule(settings.apiBaseUrl, token, jobId),
  })

  const submitQuickCapture = async (payload: MemoryStoreRequest) => {
    const result = await storeMemoryMutation.mutateAsync(payload)
    appendActivity({
      kind: "memory",
      title: `Stored memory in ${titleize(payload.domain)}`,
      description: shortenText(payload.content, 88),
      tone: normalizeDomain(payload.domain),
      badge: "Memory",
      at: new Date().toISOString(),
      href: "/knowledge",
    })
    return result
  }

  const submitChat = async (message: string) => {
    const submittedAt = new Date().toISOString()

    setChatHistory((current) => [
      ...current,
      {
        id: createId("chat"),
        role: "user" as const,
        content: message,
        at: submittedAt,
        sessionId,
      },
    ].slice(-30))

    const response = await chatMutation.mutateAsync(message)

    setChatHistory((current) => [
      ...current,
      {
        id: createId("chat"),
        role: "assistant" as const,
        content: response.response,
        at: new Date().toISOString(),
        agentId: response.agent_id,
        sessionId: response.session_id,
      },
    ].slice(-30))

    appendActivity({
      kind: "chat",
      title: `${titleize(response.agent_id.replace("-agent", ""))} agent replied`,
      description: shortenText(response.response, 88),
      tone: domainFromAgentId(response.agent_id),
      badge: "Chat",
      at: new Date().toISOString(),
      href: "/",
    })

    if (settings.rememberSession) {
      setStoredSessionId(response.session_id)
    }

    return response
  }

  const submitSchedule = async (payload: CreateScheduleInput) => {
    const response = await createScheduleMutation.mutateAsync(payload)
    setScheduleDrafts((current) => [
      {
        jobId: response.job_id,
        task: payload.task,
        agentId: payload.agent_id ?? "",
        createdAt: new Date().toISOString(),
      },
      ...current,
    ].slice(0, 24))
    appendActivity({
      kind: "schedule",
      title: `${titleize(payload.task.replace("tasks.", ""))} scheduled`,
      description: `${titleize(payload.schedule_type)} job ${response.job_id} is now ${response.status}.`,
      tone: domainFromAgentId(payload.agent_id),
      badge: "Schedule",
      at: new Date().toISOString(),
      href: "/schedules",
    })
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["schedules"] }),
      queryClient.invalidateQueries({ queryKey: ["schedule-stats"] }),
    ])
    return response
  }

  const cancelSchedule = async (jobId: string) => {
    const response = await cancelScheduleMutation.mutateAsync(jobId)
    appendActivity({
      kind: "schedule",
      title: response.cancelled ? "Schedule cancelled" : "Schedule already complete",
      description: jobId,
      tone: "system",
      badge: "Schedule",
      at: new Date().toISOString(),
      href: "/schedules",
    })
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["schedules"] }),
      queryClient.invalidateQueries({ queryKey: ["schedule-stats"] }),
    ])
    return response
  }

  const routeMeta = useMemo(() => getRouteMeta(location.pathname), [location.pathname])
  const agents = agentsQuery.data?.agents ?? EMPTY_AGENTS
  const jobs = schedulesQuery.data?.jobs ?? EMPTY_JOBS

  useEffect(() => {
    if (meQuery.data && JSON.stringify(meQuery.data) !== JSON.stringify(settings.authUser)) {
      setSettings((current) => ({ ...current, authUser: meQuery.data }))
    }
  }, [meQuery.data, setSettings, settings.authUser])

  useEffect(() => {
    const status = meQuery.error instanceof ApiError ? meQuery.error.status : null
    if (status === 401 && refreshToken && !refreshMutation.isPending) {
      void refreshMutation.mutateAsync().catch(() => {
        clearAuthSession()
      })
    }
  }, [clearAuthSession, meQuery.error, refreshMutation, refreshToken])

  const combinedActivity = useMemo(() => {
    const remoteEvents: ActivityEvent[] = []

    if (healthQuery.data) {
      remoteEvents.push({
        id: "activity-health",
        kind: "system",
        title: `${titleize(healthQuery.data.status)} API status`,
        description: `${healthQuery.data.service} · ${healthQuery.data.environment} · v${healthQuery.data.version}`,
        tone: "system",
        badge: "Health",
        at: new Date().toISOString(),
      })
    }

    for (const agent of agents.slice(0, 3)) {
      remoteEvents.push({
        id: `activity-agent-${agent.agent_id}`,
        kind: "system",
        title: `${titleize(agent.agent_type)} agent is ${agent.status}`,
        description: `${agent.capabilities.slice(0, 3).map(titleize).join(", ") || "No capabilities exposed yet"}`,
        tone: domainFromAgentId(agent.agent_id),
        badge: "Agent",
        at: agent.statistics.last_activity ?? new Date().toISOString(),
        href: `/agents/${agent.agent_id}`,
      })
    }

    for (const job of jobs.slice(0, 4)) {
      remoteEvents.push({
        id: `activity-job-${job.job_id}`,
        kind: "schedule",
        title: job.name,
        description: `${titleize(job.schedule_type)} · ${titleize(job.status)} · ${titleize(job.category)}`,
        tone: mapScheduleTone(job.category),
        badge: "Schedule",
        at: job.next_run_at ?? job.scheduled_at,
        href: "/schedules",
      })
    }

    return [...activityLog, ...remoteEvents]
      .sort((left, right) => new Date(right.at).getTime() - new Date(left.at).getTime())
      .filter((event, index, array) => array.findIndex((candidate) => candidate.id === event.id) === index)
      .slice(0, 8)
  }, [activityLog, agents, healthQuery.data, jobs])

  const recentChat = useMemo(() => chatHistory.slice(-8).reverse(), [chatHistory])

  return (
    <div className={`app-shell${settings.reducedMotion ? " reduced-motion" : ""}`}>
      <aside className="sidebar surface-shell">
        <div className="brand-block">
          <div className="brand-mark">
            <BrainCircuit size={18} />
          </div>
          <div>
            <h1>MindYarn</h1>
            <p>Focused second-brain workspace</p>
          </div>
        </div>

        <div className="sidebar-section-label">Workspace</div>
        <nav className="nav-list" aria-label="Primary navigation">
          {NAV_ITEMS.map(({ to, label, icon: Icon, exact }) => (
            <NavLink
              key={to}
              to={to}
              end={exact}
              className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
            >
              <Icon size={18} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-section-label">Agents</div>
        <div className="agent-mini-stack">
          {(agents.length > 0 ? agents : fallbackAgentSummaries()).slice(0, 3).map((agent) => {
            const tone = domainFromAgentId(agent.agent_id)
            return (
              <NavLink key={agent.agent_id} to={`/agents/${agent.agent_id}`} className="agent-mini-card surface-card">
                <span className={`agent-mini-strip ${classForTone(tone)}`} />
                <div className="agent-mini-copy">
                  <strong>{titleize(agent.agent_type)}</strong>
                  <span>
                    {agent.statistics.last_activity
                      ? `Seen ${formatRelativeTime(agent.statistics.last_activity)}`
                      : agent.status === "active"
                        ? "Ready for requests"
                        : "Waiting for first request"}
                  </span>
                </div>
                <span className={`status-dot ${agent.status === "active" ? "live" : "idle"}`} />
              </NavLink>
            )
          })}
        </div>

          <div className="sidebar-footer surface-control">
            <div className="profile-avatar">M</div>
            <div>
              <div className="profile-name">{settings.authUser?.display_name ?? settings.authUser?.email ?? jwtPayload?.sub ?? "MindYarn user"}</div>
              <div className="profile-meta">{settings.authUser?.customer_id ?? jwtPayload?.cid ?? "JWT not configured"}</div>
            </div>
          </div>
      </aside>

      <div className="app-main">
        <header className="topbar surface-shell">
          <div>
            <div className="topbar-eyebrow">{routeMeta.eyebrow}</div>
            <h2>{routeMeta.title}</h2>
            <p>{routeMeta.description}</p>
          </div>

          <TopbarSearch
            onSubmit={(query) => navigate(`/knowledge?q=${encodeURIComponent(query)}`)}
          />

            <div className="topbar-actions">
              <div className={`status-pill ${hasToken ? "connected" : "warning"}`}>
                <ShieldCheck size={14} />
                <span>{hasToken ? "Signed in" : "Sign in needed"}</span>
              </div>
            <button type="button" className="icon-button surface-control" onClick={() => navigate("/settings") }>
              <Bell size={18} />
            </button>
            <button type="button" className="icon-button surface-control" onClick={() => navigate("/knowledge") }>
              <Plus size={18} />
            </button>
          </div>
        </header>

        <main className="content-column">
          <Routes>
            <Route
              path="/"
              element={
                <DashboardPage
                  hasToken={hasToken}
                  health={healthQuery.data}
                  healthError={toMessage(healthQuery.error)}
                  agents={agents}
                  jobs={jobs}
                  activities={combinedActivity}
                  recentChat={recentChat}
                  onQuickCapture={submitQuickCapture}
                  onChatSubmit={submitChat}
                  capturing={storeMemoryMutation.isPending}
                  chatting={chatMutation.isPending}
                  error={toMessage(storeMemoryMutation.error) ?? toMessage(chatMutation.error)}
                />
              }
            />
            <Route
              path="/agents"
              element={<AgentsIndexPage hasToken={hasToken} agents={agents} loading={agentsQuery.isLoading} error={toMessage(agentsQuery.error)} />}
            />
            <Route
              path="/agents/:agentId"
              element={
                <AgentDetailPage
                  apiBaseUrl={settings.apiBaseUrl}
                  token={token}
                  hasToken={hasToken}
                  localDrafts={scheduleDrafts}
                  onCreateSchedule={submitSchedule}
                  creating={createScheduleMutation.isPending}
                  createError={toMessage(createScheduleMutation.error)}
                />
              }
            />
            <Route
              path="/knowledge"
              element={
                <KnowledgePage
                  apiBaseUrl={settings.apiBaseUrl}
                  token={token}
                  hasToken={hasToken}
                  defaultDomain={settings.defaultMemoryDomain}
                  onActivity={appendActivity}
                />
              }
            />
            <Route
              path="/schedules"
              element={
                <SchedulesPage
                  hasToken={hasToken}
                  jobs={jobs}
                  stats={scheduleStatsQuery.data}
                  loading={schedulesQuery.isLoading || scheduleStatsQuery.isLoading}
                  error={toMessage(schedulesQuery.error) ?? toMessage(scheduleStatsQuery.error)}
                  defaultTimezone={settings.defaultScheduleTimezone}
                  onCreate={submitSchedule}
                  onCancel={cancelSchedule}
                  creating={createScheduleMutation.isPending}
                  cancelling={cancelScheduleMutation.isPending}
                  mutationError={toMessage(createScheduleMutation.error) ?? toMessage(cancelScheduleMutation.error)}
                />
              }
            />
            <Route
              path="/settings"
              element={
                <SettingsPage
                  settings={settings}
                  onChange={setSettings}
                  jwtPayload={jwtPayload}
                  healthStatus={healthQuery.data?.status}
                  healthError={toMessage(healthQuery.error)}
                  currentUser={settings.authUser}
                  onLogin={(payload) => loginMutation.mutateAsync(payload)}
                  onRegister={(payload) => registerMutation.mutateAsync(payload)}
                  onRefresh={() => refreshMutation.mutateAsync()}
                  onLogout={() => logoutMutation.mutateAsync()}
                  authNotice={authNotice}
                  loginError={toMessage(loginMutation.error)}
                  registerError={toMessage(registerMutation.error)}
                  refreshError={toMessage(refreshMutation.error)}
                  logoutError={toMessage(logoutMutation.error)}
                  authBusy={
                    loginMutation.isPending ||
                    registerMutation.isPending ||
                    refreshMutation.isPending ||
                    logoutMutation.isPending
                  }
                />
              }
            />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>

      <nav className="mobile-nav surface-shell" aria-label="Bottom navigation">
        {NAV_ITEMS.map(({ to, label, icon: Icon, exact }) => (
          <NavLink
            key={to}
            to={to}
            end={exact}
            className={({ isActive }) => `mobile-link${isActive ? " active" : ""}`}
          >
            <Icon size={18} />
            <span>{label}</span>
          </NavLink>
        ))}
      </nav>
    </div>
  )
}

function DashboardPage(props: {
  hasToken: boolean
  health?: { status: string; service: string; environment: string; version: string }
  healthError: string | null
  agents: AgentSummary[]
  jobs: ScheduleStatus[]
  activities: ActivityEvent[]
  recentChat: ChatMessage[]
  onQuickCapture: (payload: MemoryStoreRequest) => Promise<unknown>
  onChatSubmit: (message: string) => Promise<unknown>
  capturing: boolean
  chatting: boolean
  error: string | null
}) {
  const [captureValue, setCaptureValue] = useState("")
  const [captureDomain, setCaptureDomain] = useState<DomainTone>("general")
  const [chatValue, setChatValue] = useState("")

  const stats: Array<{ label: string; value: string; meta: string; tone: DomainTone; icon: LucideIcon }> = [
    {
      label: "API status",
      value: props.health ? titleize(props.health.status) : props.healthError ? "Error" : "Loading",
      meta: props.health ? `${props.health.environment} environment` : props.healthError ?? "Waiting for server",
      tone: (props.health?.status === "healthy" ? "personal" : "system") as DomainTone,
      icon: ShieldCheck,
    },
    {
      label: "Registered agents",
      value: String(props.agents.length),
      meta: props.agents.filter((agent) => agent.status === "active").length + " active now",
      tone: "business",
      icon: Bot,
    },
    {
      label: "Scheduled jobs",
      value: String(props.jobs.length),
      meta: props.jobs[0] ? `Next run ${formatRelativeTime(props.jobs[0].next_run_at ?? props.jobs[0].scheduled_at)}` : "Create your first scheduler job",
      tone: "research",
      icon: CalendarClock,
    },
    {
      label: "Recent actions",
      value: String(props.activities.length),
      meta: props.recentChat[0] ? `Last reply ${formatRelativeTime(props.recentChat[0].at)}` : "No chat messages yet",
      tone: "general",
      icon: Activity,
    },
  ]

  const submitCapture = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!captureValue.trim()) {
      return
    }

    await props.onQuickCapture({
      content: captureValue.trim(),
      domain: captureDomain,
      metadata: { source: "frontend-quick-capture" },
      importance: 0.6,
    })

    setCaptureValue("")
  }

  const submitChat = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!chatValue.trim()) {
      return
    }

    await props.onChatSubmit(chatValue.trim())
    setChatValue("")
  }

  const domainCounts = props.activities.reduce<Record<DomainTone, number>>(
    (counts, event) => {
      counts[event.tone] += 1
      return counts
    },
    { personal: 0, business: 0, research: 0, general: 0, system: 0 },
  )

  return (
    <div className="page-stack">
      <section className="stats-grid">
        {stats.map((stat) => (
          <article key={stat.label} className="stat-card surface-card">
            <div className={`stat-icon surface-muted ${classForTone(stat.tone)}`}>
              <stat.icon size={20} />
            </div>
            <div>
              <div className="stat-value">{stat.value}</div>
              <div className="stat-label">{stat.label}</div>
              <div className="stat-meta">{stat.meta}</div>
            </div>
          </article>
        ))}
      </section>

      {!props.hasToken ? <TokenGate /> : null}
      {props.error ? <InlineNotice tone="danger" message={props.error} /> : null}

      <section className="dashboard-grid">
        <article className="panel surface-card span-two">
          <PanelHeader title="Activity Feed" eyebrow="Live backend events" />
          <div className="activity-list">
            {props.activities.map((event) => (
              <div key={event.id} className="activity-item surface-control">
                <span className={`activity-strip ${classForTone(event.tone)}`} />
                <div className={`activity-icon surface-muted ${classForTone(event.tone)}`}>
                  <Sparkles size={16} />
                </div>
                <div className="activity-copy">
                  <strong>{event.title}</strong>
                  <span>{event.description}</span>
                </div>
                <div className="activity-meta">
                  <span>{formatRelativeTime(event.at)}</span>
                  <span className={`chip ${classForTone(event.tone)}`}>{event.badge}</span>
                </div>
              </div>
            ))}
          </div>
        </article>

        <article className="panel surface-card">
          <PanelHeader title="Agent Activity" eyebrow="Runtime registry" />
          <div className="agent-status-list">
            {(props.agents.length > 0 ? props.agents : fallbackAgentSummaries()).slice(0, 3).map((agent) => {
              const tone = domainFromAgentId(agent.agent_id)
              return (
                <div key={agent.agent_id} className="agent-status-card surface-control">
                  <div className={`avatar-badge ${classForTone(tone)}`}>{agent.agent_type[0].toUpperCase()}</div>
                  <div>
                    <strong>{titleize(agent.agent_type)}</strong>
                    <div className="status-row">
                      <span className={`status-dot ${agent.status === "active" ? "live" : "idle"}`} />
                      <span>{titleize(agent.status)}</span>
                    </div>
                    <div className="progress-track">
                      <span
                        className={`progress-fill ${classForTone(tone)}`}
                        style={{ width: `${Math.max(18, Math.min(92, agent.statistics.total_requests * 7 || 32))}%` }}
                      />
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        </article>
      </section>

      <section className="dashboard-bottom">
        <article className="panel surface-card">
          <PanelHeader title="Memory Graph" eyebrow="Domain pulse" />
          <div className="graph-frame surface-muted">
            <svg viewBox="0 0 320 180" aria-hidden="true">
              <g stroke="rgba(71,84,103,0.28)" strokeWidth="1.2">
                <line x1="60" y1="94" x2="152" y2="50" />
                <line x1="60" y1="94" x2="150" y2="136" />
                <line x1="152" y1="50" x2="254" y2="72" />
                <line x1="150" y1="136" x2="250" y2="112" />
                <line x1="152" y1="50" x2="250" y2="112" />
              </g>
              <circle cx="60" cy="94" r={16 + domainCounts.personal} className="svg-personal" />
              <circle cx="152" cy="50" r={14 + domainCounts.business} className="svg-business" />
              <circle cx="150" cy="136" r={13 + domainCounts.research} className="svg-research" />
              <circle cx="254" cy="72" r={12 + domainCounts.general} className="svg-general" />
              <circle cx="250" cy="112" r={10 + domainCounts.system} className="svg-system" />
            </svg>
          </div>
          <div className="legend-row">
            {(["personal", "business", "research", "general", "system"] as DomainTone[]).map((tone) => (
              <span key={tone} className={`chip ${classForTone(tone)}`}>
                {DOMAIN_LABELS[tone]} {domainCounts[tone]}
              </span>
            ))}
          </div>
        </article>

        <article className="panel surface-card">
          <PanelHeader title="Upcoming Tasks" eyebrow="Scheduler queue" />
          <div className="task-list">
            {props.jobs.length > 0 ? (
              props.jobs.slice(0, 5).map((job) => (
                <div key={job.job_id} className="task-item">
                  <span className={`check-mark ${job.status === "scheduled" ? "ready" : "done"}`}>
                    {job.status === "scheduled" ? <Clock3 size={12} /> : <CheckCircle2 size={12} />}
                  </span>
                  <div>
                    <strong>{job.name}</strong>
                    <span>{titleize(job.task_type.replace("tasks.", ""))}</span>
                  </div>
                  <span className="task-time">{formatDateTime(job.next_run_at ?? job.scheduled_at)}</span>
                </div>
              ))
            ) : (
              <EmptyState title="No schedules yet" description="Create cron, interval, or one-time jobs from the Schedules page." />
            )}
          </div>
        </article>

        <article className="panel surface-card">
          <PanelHeader title="Quick Capture" eyebrow="Write straight into memory" />
          <form className="panel-form" onSubmit={submitCapture}>
            <textarea
              value={captureValue}
              onChange={(event) => setCaptureValue(event.target.value)}
              className="surface-muted"
              placeholder="Drop a thought, research note, follow-up, or insight..."
            />
            <div className="chip-row">
              {(["general", "personal", "business", "research"] as DomainTone[]).map((tone) => (
                <button
                  key={tone}
                  type="button"
                  className={`chip-button ${captureDomain === tone ? "active" : ""} ${classForTone(tone)}`}
                  onClick={() => setCaptureDomain(tone)}
                >
                  {DOMAIN_LABELS[tone]}
                </button>
              ))}
            </div>
            <button type="submit" className="primary-button" disabled={!props.hasToken || props.capturing || !captureValue.trim()}>
              {props.capturing ? <LoaderCircle size={16} className="spin" /> : <Plus size={16} />}
              <span>Capture memory</span>
            </button>
          </form>
        </article>
      </section>

      <section className="panel surface-card">
        <PanelHeader title="Command Thread" eyebrow="Chat endpoint" />
        <div className="chat-thread surface-muted">
          {props.recentChat.length > 0 ? (
            props.recentChat.map((entry) => (
              <div key={entry.id} className={`chat-bubble ${entry.role === "user" ? "user" : "assistant"}`}>
                <div className="chat-meta">
                  <span>{entry.role === "user" ? "You" : titleize(entry.agentId ?? "assistant")}</span>
                  <span>{formatRelativeTime(entry.at)}</span>
                </div>
                <p>{entry.content}</p>
              </div>
            ))
          ) : (
            <EmptyState title="No conversations yet" description="Ask the assistant about priorities, revenue, memory lookups, or schedule planning." />
          )}
        </div>
        <form className="chat-form" onSubmit={submitChat}>
          <textarea
            value={chatValue}
            onChange={(event) => setChatValue(event.target.value)}
            className="surface-muted"
            placeholder="What should I focus on today?"
          />
          <button type="submit" className="primary-button" disabled={!props.hasToken || props.chatting || !chatValue.trim()}>
            {props.chatting ? <LoaderCircle size={16} className="spin" /> : <Command size={16} />}
            <span>Send to agents</span>
          </button>
        </form>
      </section>
    </div>
  )
}

function AgentsIndexPage(props: {
  hasToken: boolean
  agents: AgentSummary[]
  loading: boolean
  error: string | null
}) {
  const items = props.agents.length > 0 ? props.agents : fallbackAgentSummaries()

  return (
    <div className="page-stack">
      <PageLead
        title="Agent Registry"
        description="Inspect the active agent registry, drill into health snapshots, and open domain-specific operational views."
      />
      {!props.hasToken ? <TokenGate /> : null}
      {props.error ? <InlineNotice tone="danger" message={props.error} /> : null}
      {props.loading ? <LoadingPanel label="Loading agent registry" /> : null}
      <section className="results-grid">
        {items.map((agent) => {
          const fallback = AGENT_FALLBACKS[agent.agent_id] ?? AGENT_FALLBACKS["personal-agent"]
          const tone = domainFromAgentId(agent.agent_id)
          return (
            <NavLink key={agent.agent_id} to={`/agents/${agent.agent_id}`} className="result-card surface-card">
              <div className={`result-strip ${classForTone(tone)}`} />
              <div className="result-body">
                <div className="result-heading">
                  <div className={`avatar-badge large ${classForTone(tone)}`}>{fallback.initials}</div>
                  <div>
                    <h3>{titleize(agent.agent_type)}</h3>
                    <p>{fallback.summary}</p>
                  </div>
                </div>
                <div className="detail-grid compact">
                  <div>
                    <span className="detail-label">Status</span>
                    <strong>{titleize(agent.status)}</strong>
                  </div>
                  <div>
                    <span className="detail-label">Requests</span>
                    <strong>{agent.statistics.total_requests}</strong>
                  </div>
                </div>
                <div className="chip-row">
                  {agent.capabilities.slice(0, 4).map((capability) => (
                    <span key={capability} className={`chip ${classForTone(tone)}`}>
                      {titleize(capability)}
                    </span>
                  ))}
                </div>
              </div>
            </NavLink>
          )
        })}
      </section>
    </div>
  )
}

function AgentDetailPage(props: {
  apiBaseUrl: string
  token: string
  hasToken: boolean
  localDrafts: ScheduleDraft[]
  onCreateSchedule: (payload: CreateScheduleInput) => Promise<unknown>
  creating: boolean
  createError: string | null
}) {
  const { agentId = "" } = useParams()
  const detailQuery = useQuery({
    queryKey: ["agent", props.apiBaseUrl, props.token, agentId],
    queryFn: () => api.getAgent(props.apiBaseUrl, props.token, agentId),
    enabled: props.hasToken && Boolean(agentId),
  })
  const statusQuery = useQuery({
    queryKey: ["agent-status", props.apiBaseUrl, props.token, agentId],
    queryFn: () => api.getAgentStatus(props.apiBaseUrl, props.token, agentId),
    enabled: props.hasToken && Boolean(agentId),
  })

  const detail = detailQuery.data
  const status = statusQuery.data
  const fallback = AGENT_FALLBACKS[agentId] ?? AGENT_FALLBACKS["personal-agent"]
  const tone = domainFromAgentId(agentId)
  const recommendedTasks = recommendedTasksForAgent(agentId)
  const queue = props.localDrafts.filter((draft) => draft.agentId === agentId)

  const createTemplate = async (task: typeof TASK_OPTIONS[number]) => {
    const payload: CreateScheduleInput = {
      task: task.value,
      agent_id: agentId,
      category: task.category,
      name: `${titleize(detail?.agent_type ?? agentId.replace("-agent", ""))} · ${task.label}`,
      schedule_type: task.value === "tasks.check_emails" ? "interval" : "cron",
      cron: task.value === "tasks.check_emails" ? undefined : "0 9 * * *",
      interval_seconds: task.value === "tasks.check_emails" ? 3600 : undefined,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
      enabled: true,
    }
    await props.onCreateSchedule(payload)
  }

  return (
    <div className="page-stack">
      <PageLead
        title={detail ? titleize(detail.agent_type) : titleize(agentId.replace("-agent", ""))}
        description="Agent-specific status, runtime health, and queue-oriented controls for the current backend runtime."
      />
      {!props.hasToken ? <TokenGate /> : null}
      {toMessage(detailQuery.error) || toMessage(statusQuery.error) || props.createError ? (
        <InlineNotice tone="danger" message={toMessage(detailQuery.error) ?? toMessage(statusQuery.error) ?? props.createError ?? ""} />
      ) : null}

      {detail ? (
        <section className="hero-card surface-card">
          <div className={`hero-avatar ${classForTone(tone)}`}>{fallback.initials}</div>
          <div>
            <div className="eyebrow-light">{detail.agent_id}</div>
            <h3>{titleize(detail.agent_type)} agent</h3>
            <p>{fallback.summary}</p>
            <div className="hero-meta-row">
              <span className={`chip ${classForTone(tone)}`}>{titleize(detail.status)}</span>
              <span className="chip neutral">{titleize(detail.lifecycle_phase)}</span>
              <span className="chip neutral">Version {detail.version}</span>
            </div>
            <div className="progress-wrap">
              <div className="progress-heading">
                <span>Request volume</span>
                <span>{detail.statistics.total_requests} total</span>
              </div>
              <div className="progress-track">
                <span className={`progress-fill ${classForTone(tone)}`} style={{ width: `${Math.min(100, Math.max(14, detail.statistics.total_requests * 6))}%` }} />
              </div>
            </div>
          </div>
          <div className="hero-side-info surface-control">
            <div>
              <span className="detail-label">Health</span>
              <strong>{status ? titleize(status.health) : "Unknown"}</strong>
            </div>
            <div>
              <span className="detail-label">Namespace</span>
              <strong>{detail.configuration.memory_namespace}</strong>
            </div>
            <div>
              <span className="detail-label">Last activity</span>
              <strong>{formatDateTime(detail.statistics.last_activity)}</strong>
            </div>
          </div>
        </section>
      ) : props.hasToken ? (
        <LoadingPanel label="Loading agent detail" />
      ) : null}

      <section className="agent-layout">
        <article className="panel surface-card">
          <PanelHeader title="Task Queue" eyebrow="Recommended scheduler templates" />
          <div className="queue-list">
            {recommendedTasks.map((task) => (
              <div key={task.value} className="queue-card surface-control">
                <span className={`queue-dot ${classForTone(tone)}`} />
                <div className="queue-copy">
                  <strong>{task.label}</strong>
                  <span>{task.description}</span>
                </div>
                <span className="chip neutral">{titleize(task.category)}</span>
                <button type="button" className="ghost-button" disabled={!props.hasToken || props.creating} onClick={() => void createTemplate(task)}>
                  {props.creating ? <LoaderCircle size={16} className="spin" /> : <ArrowUpRight size={16} />}
                  <span>Schedule</span>
                </button>
              </div>
            ))}
          </div>

          <div className="queue-history surface-muted">
            <h4>Created from this page</h4>
            {queue.length > 0 ? (
              queue.slice(0, 4).map((draft) => (
                <div key={draft.jobId} className="queue-history-item">
                  <span>{titleize(draft.task.replace("tasks.", ""))}</span>
                  <span>{formatRelativeTime(draft.createdAt)}</span>
                </div>
              ))
            ) : (
              <p>No agent-linked schedules created from this frontend yet.</p>
            )}
          </div>
        </article>

        <aside className="memory-panel surface-card">
          <PanelHeader title="Runtime Snapshot" eyebrow="Read-only support panel" />
          {detail ? (
            <div className="memory-stack">
              <div className="memory-item surface-control">
                <strong>Capabilities</strong>
                <p>{detail.capabilities.map(titleize).join(", ") || "No capability tags exposed."}</p>
              </div>
              <div className="memory-item surface-control">
                <strong>Autonomy policy</strong>
                <p>
                  {titleize(detail.configuration.autonomy_level)} · {detail.configuration.max_actions_per_session} max actions per session
                </p>
              </div>
              <div className="memory-item surface-control">
                <strong>Response timings</strong>
                <p>
                  Average {detail.statistics.avg_response_time_ms?.toFixed(1) ?? "-"} ms · last {status?.last_response_time_ms?.toFixed(1) ?? "-"} ms
                </p>
              </div>
              <div className="memory-item surface-control">
                <strong>Error window</strong>
                <p>
                  5 min: {status?.error_count_5min ?? 0} · 1 hr: {status?.error_count_1hr ?? 0}
                </p>
              </div>
            </div>
          ) : (
            <EmptyState title="Agent detail unavailable" description="Load a valid JWT to inspect the registry-backed detail response." />
          )}
        </aside>
      </section>
    </div>
  )
}

function KnowledgePage(props: {
  apiBaseUrl: string
  token: string
  hasToken: boolean
  defaultDomain: string
  onActivity: (event: Omit<ActivityEvent, "id">) => void
}) {
  const [searchParams, setSearchParams] = useSearchParams()
  const query = searchParams.get("q") ?? ""
  const domain = searchParams.get("domain") ?? props.defaultDomain
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const searchMutation = useMutation({
    mutationFn: (payload: { query: string; domain?: string }) =>
      api.searchMemory(props.apiBaseUrl, props.token, {
        query: payload.query,
        domain: payload.domain && payload.domain !== "all" ? payload.domain : undefined,
        limit: 12,
        min_importance: 0,
      }),
    onSuccess: (results, payload) => {
      props.onActivity({
        kind: "memory",
        title: `Memory search returned ${results.length} result${results.length === 1 ? "" : "s"}`,
        description: payload.query,
        tone: normalizeDomain(payload.domain ?? "general"),
        badge: "Search",
        at: new Date().toISOString(),
      })
    },
  })

  const detailQuery = useQuery({
    queryKey: ["memory-detail", props.apiBaseUrl, props.token, selectedId],
    queryFn: () => api.getMemory(props.apiBaseUrl, props.token, selectedId ?? ""),
    enabled: props.hasToken && Boolean(selectedId),
  })

  useEffect(() => {
    const q = searchParams.get("q")
    if (!props.hasToken || !q) {
      return
    }

    void searchMutation.mutateAsync({
      query: q,
      domain: searchParams.get("domain") ?? props.defaultDomain,
    })
  }, [props.defaultDomain, props.hasToken, searchMutation, searchParams])

  const submitSearch = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!query.trim()) {
      return
    }

    setSearchParams({ q: query.trim(), domain })
    await searchMutation.mutateAsync({ query: query.trim(), domain })
  }

  const results = searchMutation.data ?? []

  return (
    <div className="page-stack">
      <PageLead
        title="Knowledge Base"
        description="Search memory by natural language, inspect full entries, and keep retrieval aligned with the current backend memory endpoints."
      />
      {!props.hasToken ? <TokenGate /> : null}
      {toMessage(searchMutation.error) || toMessage(detailQuery.error) ? (
        <InlineNotice tone="danger" message={toMessage(searchMutation.error) ?? toMessage(detailQuery.error) ?? ""} />
      ) : null}

      <section className="search-hero surface-card">
        <form onSubmit={submitSearch}>
          <label className="search-hero-input surface-muted">
            <Search size={18} />
            <input
              value={query}
              onChange={(event) => setSearchParams({ q: event.target.value, domain })}
              placeholder="Search your memory graph for anything meaningful..."
            />
          </label>
          <div className="chip-row wrap-top-gap">
            {["all", "general", "personal", "business", "research"].map((item) => (
              <button
                key={item}
                type="button"
                className={`chip-button ${domain === item ? "active" : ""} ${classForTone(normalizeDomain(item))}`}
                onClick={() => setSearchParams({ q: query, domain: item })}
              >
                {item === "all" ? "All domains" : DOMAIN_LABELS[normalizeDomain(item)]}
              </button>
            ))}
          </div>
          <div className="search-actions">
            <button type="submit" className="primary-button" disabled={!props.hasToken || searchMutation.isPending || !query.trim()}>
              {searchMutation.isPending ? <LoaderCircle size={16} className="spin" /> : <Search size={16} />}
              <span>Search memory</span>
            </button>
          </div>
        </form>
      </section>

      <section className="knowledge-layout">
        <div className="results-grid">
          {results.length > 0 ? (
            results.map((entry) => (
              <button key={entry.id} type="button" className="result-card surface-card result-button" onClick={() => setSelectedId(entry.id)}>
                <div className={`result-strip ${classForTone(normalizeDomain(entry.domain))}`} />
                <div className="result-body">
                  <h3>{shortenText(entry.content, 56)}</h3>
                  <p>{shortenText(String(entry.metadata.type ?? entry.metadata.source ?? entry.content), 120)}</p>
                  <div className="result-footer">
                    <span className="result-meta">{formatDateTime(entry.updated_at)}</span>
                    <span className={`chip ${classForTone(normalizeDomain(entry.domain))}`}>
                      {titleize(entry.domain)} · {Math.round(entry.importance * 100)}%
                    </span>
                  </div>
                </div>
              </button>
            ))
          ) : (
            <div className="panel surface-card full-span">
              <EmptyState title="No search results yet" description="Run a semantic query once a JWT is configured and memories have been stored." />
            </div>
          )}
        </div>

        <aside className="memory-panel surface-card">
          <PanelHeader title="Entry Detail" eyebrow="GET /api/v1/memory/{id}" />
          {detailQuery.isLoading ? <LoadingPanel label="Loading memory entry" /> : null}
          {detailQuery.data ? (
            <div className="memory-stack">
              <div className="memory-item surface-control">
                <strong>ID</strong>
                <p>{detailQuery.data.id}</p>
              </div>
              <div className="memory-item surface-control">
                <strong>Content</strong>
                <p>{detailQuery.data.content}</p>
              </div>
              <div className="memory-item surface-control">
                <strong>Metadata</strong>
                <p>{Object.entries(detailQuery.data.metadata).map(([key, value]) => `${key}: ${String(value)}`).join(" · ") || "No metadata"}</p>
              </div>
              <div className="memory-item surface-control">
                <strong>Timestamps</strong>
                <p>Created {formatDateTime(detailQuery.data.created_at)} · Updated {formatDateTime(detailQuery.data.updated_at)}</p>
              </div>
            </div>
          ) : (
            <EmptyState title="Select a result" description="Open any memory card to fetch its full detail payload." />
          )}
        </aside>
      </section>
    </div>
  )
}

function SchedulesPage(props: {
  hasToken: boolean
  jobs: ScheduleStatus[]
  stats?: { total: number; by_status: Record<string, number>; by_category: Record<string, number>; by_schedule_type: Record<string, number> }
  loading: boolean
  error: string | null
  defaultTimezone: string
  onCreate: (payload: CreateScheduleInput) => Promise<unknown>
  onCancel: (jobId: string) => Promise<unknown>
  creating: boolean
  cancelling: boolean
  mutationError: string | null
}) {
  const [taskType, setTaskType] = useState<string>(TASK_OPTIONS[0].value)
  const [scheduleType, setScheduleType] = useState<"cron" | "interval" | "one_time">("cron")
  const [cron, setCron] = useState("0 9 * * *")
  const [intervalSeconds, setIntervalSeconds] = useState("3600")
  const [runAt, setRunAt] = useState("")
  const [timezone, setTimezone] = useState(props.defaultTimezone)

  const currentTask = getTaskOption(taskType) ?? TASK_OPTIONS[0]

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const payload: CreateScheduleInput = {
      task: taskType,
      name: currentTask.label,
      schedule_type: scheduleType,
      cron: scheduleType === "cron" ? cron : undefined,
      interval_seconds: scheduleType === "interval" ? Number(intervalSeconds) : undefined,
      run_at: scheduleType === "one_time" ? new Date(runAt).toISOString() : undefined,
      timezone,
      category: currentTask.category,
      agent_id: currentTask.agentId,
      enabled: true,
    }

    await props.onCreate(payload)
  }

  const statItems = [
    { label: "Total jobs", value: props.stats?.total ?? props.jobs.length, meta: "All customer schedules" },
    { label: "Scheduled", value: props.stats?.by_status.scheduled ?? 0, meta: "Pending next execution" },
    { label: "Reporting", value: props.stats?.by_category.reporting ?? 0, meta: "Daily or weekly summaries" },
    { label: "Intervals", value: props.stats?.by_schedule_type.interval ?? 0, meta: "Recurring monitoring loops" },
  ]

  return (
    <div className="page-stack">
      <PageLead
        title="Scheduler"
        description="Create cron, interval, and one-time jobs against the currently supported scheduler task registry."
      />
      {!props.hasToken ? <TokenGate /> : null}
      {props.error || props.mutationError ? <InlineNotice tone="danger" message={props.error ?? props.mutationError ?? ""} /> : null}
      {props.loading ? <LoadingPanel label="Loading schedules" /> : null}

      <section className="stats-grid">
        {statItems.map((item) => (
          <article key={item.label} className="stat-card surface-card">
            <div className="stat-icon surface-muted tone-business">
              <Gauge size={20} />
            </div>
            <div>
              <div className="stat-value">{item.value}</div>
              <div className="stat-label">{item.label}</div>
              <div className="stat-meta">{item.meta}</div>
            </div>
          </article>
        ))}
      </section>

      <section className="schedules-layout">
        <article className="panel surface-card">
          <PanelHeader title="Create Schedule" eyebrow="POST /api/v1/schedules" />
          <form className="settings-form" onSubmit={submit}>
            <div className="field-grid">
              <label className="field-block">
                <span>Task</span>
                <select className="surface-muted" value={taskType} onChange={(event) => setTaskType(event.target.value)}>
                  {TASK_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field-block">
                <span>Timezone</span>
                <input className="surface-muted" value={timezone} onChange={(event) => setTimezone(event.target.value)} />
              </label>
            </div>

            <div className="chip-row">
              {(["cron", "interval", "one_time"] as const).map((value) => (
                <button key={value} type="button" className={`chip-button ${scheduleType === value ? "active" : ""} tone-business`} onClick={() => setScheduleType(value)}>
                  {titleize(value)}
                </button>
              ))}
            </div>

            {scheduleType === "cron" ? (
              <label className="field-block">
                <span>Cron expression</span>
                <input className="surface-muted" value={cron} onChange={(event) => setCron(event.target.value)} placeholder="0 9 * * *" />
              </label>
            ) : null}

            {scheduleType === "interval" ? (
              <label className="field-block">
                <span>Interval seconds</span>
                <input className="surface-muted" value={intervalSeconds} onChange={(event) => setIntervalSeconds(event.target.value)} inputMode="numeric" />
              </label>
            ) : null}

            {scheduleType === "one_time" ? (
              <label className="field-block">
                <span>Run at</span>
                <input className="surface-muted" type="datetime-local" value={runAt} onChange={(event) => setRunAt(event.target.value)} />
              </label>
            ) : null}

            <div className="memory-item surface-control">
              <strong>{currentTask.label}</strong>
              <p>{currentTask.description}</p>
            </div>

            <button type="submit" className="primary-button" disabled={!props.hasToken || props.creating}>
              {props.creating ? <LoaderCircle size={16} className="spin" /> : <Plus size={16} />}
              <span>Create schedule</span>
            </button>
          </form>
        </article>

        <article className="panel surface-card">
          <PanelHeader title="Job Queue" eyebrow="GET /api/v1/schedules" />
          <div className="queue-list">
            {props.jobs.length > 0 ? (
              props.jobs.map((job) => (
                <div key={job.job_id} className="queue-card surface-control">
                  <span className={`queue-dot ${classForTone(mapScheduleTone(job.category))}`} />
                  <div className="queue-copy">
                    <strong>{job.name}</strong>
                    <span>{titleize(job.task_type.replace("tasks.", ""))} · {formatDateTime(job.next_run_at ?? job.scheduled_at)}</span>
                  </div>
                  <span className="chip neutral">{titleize(job.status)}</span>
                  <button type="button" className="ghost-button" disabled={!props.hasToken || props.cancelling} onClick={() => void props.onCancel(job.job_id)}>
                    {props.cancelling ? <LoaderCircle size={16} className="spin" /> : <Trash2 size={16} />}
                    <span>Cancel</span>
                  </button>
                </div>
              ))
            ) : (
              <EmptyState title="No jobs created" description="Use the form on the left to register the first schedule for this tenant." />
            )}
          </div>
        </article>
      </section>
    </div>
  )
}

function SettingsPage(props: {
  settings: AppSettings
  onChange: Dispatch<SetStateAction<AppSettings>>
  jwtPayload: Record<string, unknown> | null
  healthStatus?: string
  healthError: string | null
  currentUser: AppSettings["authUser"]
  onLogin: (payload: LoginInput) => Promise<unknown>
  onRegister: (payload: RegisterInput) => Promise<unknown>
  onRefresh: () => Promise<unknown>
  onLogout: () => Promise<unknown>
  authNotice: { tone: "neutral" | "danger" | "success"; message: string } | null
  loginError: string | null
  registerError: string | null
  refreshError: string | null
  logoutError: string | null
  authBusy: boolean
}) {
  const [activeSection, setActiveSection] = useState<"connection" | "auth" | "experience">("connection")
  const [loginEmail, setLoginEmail] = useState("")
  const [loginPassword, setLoginPassword] = useState("")
  const [loginCustomerId, setLoginCustomerId] = useState("")
  const [registerEmail, setRegisterEmail] = useState("")
  const [registerPassword, setRegisterPassword] = useState("")
  const [registerDisplayName, setRegisterDisplayName] = useState("")
  const [registerCustomerId, setRegisterCustomerId] = useState("")

  const authError = props.loginError ?? props.registerError ?? props.refreshError ?? props.logoutError

  const submitLogin = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    await props.onLogin({
      email: loginEmail.trim(),
      password: loginPassword,
      customer_id: loginCustomerId.trim() || undefined,
    })
    setLoginPassword("")
  }

  const submitRegister = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    await props.onRegister({
      email: registerEmail.trim(),
      password: registerPassword,
      display_name: registerDisplayName.trim() || undefined,
      customer_id: registerCustomerId.trim() || undefined,
    })
    setRegisterPassword("")
  }

  return (
    <div className="page-stack">
      <PageLead
        title="Settings"
        description="Control API connection details, supply JWT credentials, and tune how this frontend behaves on the current machine."
      />

      <section className="settings-layout">
        <aside className="settings-nav surface-card">
          {([
            ["connection", "Connection"],
            ["auth", "Authentication"],
            ["experience", "Experience"],
          ] as const).map(([key, label]) => (
            <button key={key} type="button" className={`settings-nav-item ${activeSection === key ? "active" : ""}`} onClick={() => setActiveSection(key)}>
              <span>{label}</span>
              <ChevronRight size={14} />
            </button>
          ))}
        </aside>

        <div className="settings-stack">
          {activeSection === "connection" ? (
            <section className="panel surface-card">
              <PanelHeader title="Connection" eyebrow="Base health endpoint" />
              <div className="settings-form">
                <label className="field-block">
                  <span>API base URL</span>
                  <input
                    className="surface-muted"
                    value={props.settings.apiBaseUrl}
                    onChange={(event) => props.onChange((current) => ({ ...current, apiBaseUrl: event.target.value }))}
                  />
                </label>
                <label className="field-block">
                  <span>Default scheduler timezone</span>
                  <input
                    className="surface-muted"
                    value={props.settings.defaultScheduleTimezone}
                    onChange={(event) => props.onChange((current) => ({ ...current, defaultScheduleTimezone: event.target.value }))}
                  />
                </label>
                <div className="memory-item surface-control">
                  <strong>Health probe</strong>
                  <p>
                    {props.healthStatus ? `API reports ${titleize(props.healthStatus)}.` : props.healthError ?? "Health check has not completed yet."}
                  </p>
                </div>
              </div>
            </section>
          ) : null}

          {activeSection === "auth" ? (
            <section className="panel surface-card">
              <PanelHeader title="Authentication" eyebrow="Built-in email/password auth" />
              <div className="settings-form">
                {authError ? <InlineNotice tone="danger" message={authError} /> : props.authNotice ? <InlineNotice tone={props.authNotice.tone} message={props.authNotice.message} /> : null}

                <div className="auth-grid">
                  <form className="auth-card surface-control" onSubmit={submitLogin}>
                    <div className="auth-card-head">
                      <LogIn size={18} />
                      <strong>Sign in</strong>
                    </div>
                    <label className="field-block">
                      <span>Email</span>
                      <input className="surface-muted" value={loginEmail} onChange={(event) => setLoginEmail(event.target.value)} placeholder="you@example.com" />
                    </label>
                    <label className="field-block">
                      <span>Password</span>
                      <input className="surface-muted" type="password" value={loginPassword} onChange={(event) => setLoginPassword(event.target.value)} placeholder="Your password" />
                    </label>
                    <label className="field-block">
                      <span>Customer ID</span>
                      <input className="surface-muted" value={loginCustomerId} onChange={(event) => setLoginCustomerId(event.target.value)} placeholder="Optional when email is unique" />
                    </label>
                    <button type="submit" className="primary-button" disabled={props.authBusy || !loginEmail.trim() || !loginPassword}>
                      {props.authBusy ? <LoaderCircle size={16} className="spin" /> : <KeyRound size={16} />}
                      <span>Sign in</span>
                    </button>
                  </form>

                  <form className="auth-card surface-control" onSubmit={submitRegister}>
                    <div className="auth-card-head">
                      <UserPlus size={18} />
                      <strong>Create account</strong>
                    </div>
                    <label className="field-block">
                      <span>Display name</span>
                      <input className="surface-muted" value={registerDisplayName} onChange={(event) => setRegisterDisplayName(event.target.value)} placeholder="MindYarn Operator" />
                    </label>
                    <label className="field-block">
                      <span>Email</span>
                      <input className="surface-muted" value={registerEmail} onChange={(event) => setRegisterEmail(event.target.value)} placeholder="you@example.com" />
                    </label>
                    <label className="field-block">
                      <span>Password</span>
                      <input className="surface-muted" type="password" value={registerPassword} onChange={(event) => setRegisterPassword(event.target.value)} placeholder="At least 8 characters" />
                    </label>
                    <label className="field-block">
                      <span>Customer ID</span>
                      <input className="surface-muted" value={registerCustomerId} onChange={(event) => setRegisterCustomerId(event.target.value)} placeholder="Optional workspace slug" />
                    </label>
                    <button type="submit" className="primary-button" disabled={props.authBusy || !registerEmail.trim() || !registerPassword}>
                      {props.authBusy ? <LoaderCircle size={16} className="spin" /> : <CheckCheck size={16} />}
                      <span>Create account</span>
                    </button>
                  </form>
                </div>

                <div className="inline-actions auth-actions-row">
                  <button type="button" className="ghost-button" disabled={props.authBusy || !props.settings.authRefreshToken} onClick={() => void props.onRefresh()}>
                    <ShieldCheck size={16} />
                    <span>Refresh session</span>
                  </button>
                  <button type="button" className="ghost-button" disabled={props.authBusy || !props.settings.authToken} onClick={() => void props.onLogout()}>
                    <Trash2 size={16} />
                    <span>Sign out</span>
                  </button>
                  <button type="button" className="ghost-button" onClick={() => props.onChange((current) => ({ ...current, authToken: "", authRefreshToken: "", authUser: null }))}>
                    <Trash2 size={16} />
                    <span>Clear local session</span>
                  </button>
                </div>

                <div className="memory-item surface-control">
                  <strong>Current session</strong>
                  <p>
                    {props.currentUser
                      ? `${props.currentUser.email} · ${props.currentUser.customer_id} · ${props.currentUser.roles.join(", ")}`
                      : "No authenticated user in local session."}
                  </p>
                </div>
                <div className="memory-item surface-control">
                  <strong>Decoded access token</strong>
                  <p>
                    {props.jwtPayload
                      ? Object.entries(props.jwtPayload).map(([key, value]) => `${key}: ${String(value)}`).join(" · ")
                      : "No readable JWT payload available yet."}
                  </p>
                </div>
              </div>
            </section>
          ) : null}

          {activeSection === "experience" ? (
            <section className="panel surface-card">
              <PanelHeader title="Experience" eyebrow="Local preferences" />
              <div className="settings-form">
                <label className="field-block">
                  <span>Default memory domain</span>
                  <select
                    className="surface-muted"
                    value={props.settings.defaultMemoryDomain}
                    onChange={(event) => props.onChange((current) => ({ ...current, defaultMemoryDomain: event.target.value }))}
                  >
                    <option value="general">General</option>
                    <option value="personal">Personal</option>
                    <option value="business">Business</option>
                    <option value="research">Research</option>
                  </select>
                </label>
                <div className="toggle-row">
                  <div>
                    <strong>Remember session continuity</strong>
                    <p>Reuse the same `session_id` across chat requests.</p>
                  </div>
                  <button
                    type="button"
                    className={`toggle ${props.settings.rememberSession ? "on" : ""}`}
                    onClick={() => props.onChange((current) => ({ ...current, rememberSession: !current.rememberSession }))}
                  >
                    <span />
                  </button>
                </div>
                <div className="toggle-row">
                  <div>
                    <strong>Reduce motion</strong>
                    <p>Disable optional animations and pulses in the shell.</p>
                  </div>
                  <button
                    type="button"
                    className={`toggle ${props.settings.reducedMotion ? "on" : ""}`}
                    onClick={() => props.onChange((current) => ({ ...current, reducedMotion: !current.reducedMotion }))}
                  >
                    <span />
                  </button>
                </div>
              </div>
            </section>
          ) : null}
        </div>
      </section>
    </div>
  )
}

function TopbarSearch(props: { onSubmit: (query: string) => void }) {
  const [query, setQuery] = useState("")

  return (
    <form
      className="topbar-search surface-muted"
      onSubmit={(event) => {
        event.preventDefault()
        if (!query.trim()) {
          return
        }

        props.onSubmit(query.trim())
      }}
    >
      <Search size={16} />
      <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search memories and routes..." />
      <span className="keycap">/</span>
    </form>
  )
}

function PanelHeader(props: { title: string; eyebrow: string }) {
  return (
    <div className="panel-header">
      <div>
        <div className="panel-eyebrow">{props.eyebrow}</div>
        <h3>{props.title}</h3>
      </div>
    </div>
  )
}

function PageLead(props: { title: string; description: string }) {
  return (
    <div className="page-lead">
      <div className="eyebrow-light">Subpage</div>
      <h3>{props.title}</h3>
      <p>{props.description}</p>
    </div>
  )
}

function TokenGate() {
  return (
    <section className="inline-card surface-card">
      <div>
        <strong>Authentication required</strong>
        <p>The backend protects chat, memory, agent registry, and schedules. Sign in or create an account in Settings to activate live functionality.</p>
      </div>
      <NavLink to="/settings" className="ghost-button link-button">
        <Settings2 size={16} />
        <span>Open settings</span>
      </NavLink>
    </section>
  )
}

function EmptyState(props: { title: string; description: string }) {
  return (
    <div className="empty-state">
      <Database size={18} />
      <strong>{props.title}</strong>
      <p>{props.description}</p>
    </div>
  )
}

function LoadingPanel(props: { label: string }) {
  return (
    <div className="loading-panel surface-card">
      <LoaderCircle size={18} className="spin" />
      <span>{props.label}</span>
    </div>
  )
}

function InlineNotice(props: { tone: "danger" | "neutral" | "success"; message: string }) {
  return <div className={`notice ${props.tone}`}>{props.message}</div>
}

function fallbackAgentSummaries(): AgentSummary[] {
  return [
    { agent_id: "personal-agent", agent_type: "personal", status: "active", capabilities: ["calendar", "habit", "goal"], statistics: { total_requests: 0, successful_requests: 0, failed_requests: 0, avg_response_time_ms: null, total_tokens_used: 0, last_activity: null } },
    { agent_id: "business-agent", agent_type: "business", status: "active", capabilities: ["revenue", "reporting", "budget"], statistics: { total_requests: 0, successful_requests: 0, failed_requests: 0, avg_response_time_ms: null, total_tokens_used: 0, last_activity: null } },
    { agent_id: "research-agent", agent_type: "research", status: "inactive", capabilities: ["synthesis", "search", "citations"], statistics: { total_requests: 0, successful_requests: 0, failed_requests: 0, avg_response_time_ms: null, total_tokens_used: 0, last_activity: null } },
  ]
}

function recommendedTasksForAgent(agentId: string) {
  if (agentId.includes("personal")) {
    return TASK_OPTIONS.filter((task) => ["tasks.daily_summary", "tasks.check_emails", "tasks.check_calendar"].includes(task.value))
  }

  if (agentId.includes("business")) {
    return TASK_OPTIONS.filter((task) => ["tasks.weekly_summary", "tasks.generate_insights", "tasks.index_optimise"].includes(task.value))
  }

  return TASK_OPTIONS.filter((task) => ["tasks.check_rss", "tasks.generate_insights", "tasks.weekly_summary"].includes(task.value))
}

function normalizeDomain(value: string): DomainTone {
  if (value === "personal" || value === "business" || value === "research" || value === "system") {
    return value
  }

  return "general"
}

function mapScheduleTone(category: string): DomainTone {
  if (category === "reporting") {
    return "business"
  }

  if (category === "monitoring") {
    return "personal"
  }

  if (category === "proactive") {
    return "research"
  }

  return "general"
}

function getRouteMeta(pathname: string) {
  if (pathname === "/") {
    return {
      eyebrow: "Home / Overview",
      title: "Dashboard",
      description: "Health, activity, quick capture, and live command surface.",
    }
  }

  if (pathname.startsWith("/agents/")) {
    return {
      eyebrow: "Agents / Detail",
      title: "Agent Detail",
      description: "Operational status, queue templates, and runtime metadata.",
    }
  }

  if (pathname === "/agents") {
    return {
      eyebrow: "Agents / Registry",
      title: "Agents",
      description: "Registered agent surfaces from the backend registry.",
    }
  }

  if (pathname === "/knowledge") {
    return {
      eyebrow: "Knowledge / Search",
      title: "Knowledge Base",
      description: "Semantic search and memory retrieval powered by the memory API.",
    }
  }

  if (pathname === "/schedules") {
    return {
      eyebrow: "Automation / Schedules",
      title: "Schedules",
      description: "Create and monitor scheduled backend jobs.",
    }
  }

  return {
    eyebrow: "Workspace / Settings",
    title: "Settings",
    description: "Connection, auth, and local experience controls.",
  }
}

function toMessage(error: unknown): string | null {
  if (!error) {
    return null
  }

  if (error instanceof ApiError) {
    return `${error.message} (${error.status})`
  }

  if (error instanceof Error) {
    return error.message
  }

  return "Unexpected error"
}

export default App
