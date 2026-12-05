export type TabId =
  | "overview"
  | "terminal"
  | "files"
  | "processes"
  | "coolify"
  | "docker"
  | "workloads"
  | "ai"
  | "ops"
  | "security"
  | "hardware";

export interface AuthSession {
  authenticated: boolean;
  username: string;
  server_name: string;
  mode: "live" | "demo";
  default_password_warning: boolean;
}

export interface SystemSnapshot {
  timestamp: string;
  mode: "live" | "demo";
  server_name: string;
  os: string;
  kernel: string;
  uptime_seconds: number;
  cpu: {
    model: string;
    arch: string;
    cores: number;
    threads: number;
    usage_percent: number;
    per_thread: number[];
    freq_ghz: number;
    base_ghz: number;
    boost_ghz: number;
    temp_c: number | null;
    power_w: number | null;
    tdp_range: string;
    load_avg: number[];
  };
  memory: {
    used_gb: number;
    total_gb: number;
    available_gb: number;
    percent: number;
  };
  storage: {
    mount: string;
    used_gb: number;
    total_gb: number;
    free_gb: number;
    percent: number;
    warning: boolean;
  };
  igpu: {
    model: string;
    arch: string;
    max_ghz: number;
    load_percent: number;
    vram_used_mb: number;
    vram_total_mb: number;
    temp_c: number | null;
  };
  network: {
    rx_kbps: number;
    tx_kbps: number;
    total_rx_gb: number;
    total_tx_gb: number;
  };
}

export interface TelemetryPoint {
  time: string;
  cpu: number;
  ram: number;
  igpu: number;
  net_rx: number;
  net_tx: number;
  temp: number;
}

export interface DockerContainer {
  id: string;
  name: string;
  image: string;
  status: string;
  state_text: string;
  ports: string[];
  cpu_percent: number | null;
  mem_mb: number | null;
  coolify_managed: boolean;
}

export interface CoolifyResource {
  uuid: string;
  name: string;
  kind: "application" | "service" | "database";
  fqdn: string;
  git_repository: string;
  git_branch: string;
  status: string;
  build_pack: string;
  last_deploy_at: string;
}

export interface CoolifyOverview {
  mode: "live" | "demo";
  connected: boolean;
  endpoint: string;
  token_configured: boolean;
  error?: string;
  resources: CoolifyResource[];
}

export interface ManagedProject {
  id: string;
  name: string;
  slug: string;
  type: "web" | "api" | "telegram_bot" | "python_script" | "automation" | "docker_service";
  runtime: "coolify" | "docker" | "systemd" | "script";
  path: string;
  url: string;
  coolify_uuid: string;
  docker_container: string;
  status: string;
  deployed_by: string;
  version: string;
  previous_version: string;
  release_history: { version: string; timestamp: string; deployed_by: string }[];
  ports: string[];
  health_url: string;
  resource_limits: { mem_mb?: number; cpus?: number };
  updated_at: string;
  description: string;
}

export interface AgentKitInfo {
  projects_dir: string;
  register_endpoint: string;
  header_name: string;
  key_is_default: boolean;
  manifest_example: Record<string, string>;
  agent_prompt: string;
}

export interface Workload {
  id: string;
  name: string;
  category: "telegram_bot" | "python_script" | "automation";
  runtime: "docker" | "systemd" | "script";
  target: string;
  schedule: string;
  schedule_cron: string;
  description: string;
  status: "running" | "idle" | "stopped" | "error";
  last_run: string | null;
  auto_restart: boolean;
  pid: number | null;
  last_exit_code: number | null;
  resource_limits: { mem_mb?: number };
  logs: string[];
}

export interface AiStatus {
  mode: "live" | "demo";
  online: boolean;
  endpoint: string;
  installed_models: {
    name: string;
    size_gb: number;
    family: string;
    quantization: string;
    parameter_size: string;
    modified_at: string;
  }[];
  loaded_models: {
    name: string;
    size_gb: number;
    vram_gb: number;
    expires_at: string;
  }[];
  memory_budget: {
    total_gb: number;
    os_and_containers_gb: number;
    ai_loaded_gb: number;
    free_headroom_gb: number;
    recommendation: string;
  };
}

export interface OpsOverview {
  databases: {
    name: string;
    container: string;
    status: string;
    port: number | null;
    latency_ms: number | null;
    size_label: string;
    purpose: string;
  }[];
  ssd_breakdown: {
    total_gb: number;
    used_gb: number;
    free_gb: number;
    percent: number;
    segments: { label: string; gb: number; color: string }[];
  };
  backups: {
    id: string;
    name: string;
    database_type: string;
    strategy: string;
    schedule: string;
    schedule_cron: string;
    last_run: string;
    last_status: string;
    last_size_mb: number;
    retention_days: number;
    history: {
      timestamp: string;
      status: string;
      size_mb: number;
      duration_s: number;
      artifact_path?: string;
      message?: string;
    }[];
  }[];
  quick_links: {
    id: string;
    name: string;
    url: string;
    category: string;
    description: string;
  }[];
}

export interface HardwareSpecsResponse {
  specs: { component: string; spec: string }[];
  intended_uses: string[];
  checklist: {
    id: string;
    label: string;
    expected: string;
    verified: boolean;
    notes: string;
  }[];
}

export interface SshProfile {
  id: string;
  name: string;
  host: string;
  port: number;
  username: string;
  auth_type: "key_path" | "private_key" | "password" | "agent";
  known_hosts_policy: string;
  source: "env" | "db";
  created_at: string;
}

export interface FileRoot {
  id: string;
  name: string;
  path: string;
}

export interface FileEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size_bytes: number;
  modified_at: string;
}

export interface OsProcess {
  pid: number;
  name: string;
  user: string;
  status: string;
  cpu_percent: number;
  mem_mb: number;
  command: string;
}

export interface SystemdService {
  unit: string;
  active: string;
  sub: string;
  description: string;
}

export interface AlertItem {
  id: string;
  severity: "critical" | "warning" | "info";
  source: string;
  title: string;
  message: string;
  acknowledged: boolean;
  created_at: string;
  acknowledged_at: string | null;
}

export interface AgentTokenMeta {
  id: string;
  name: string;
  prefix: string;
  scopes: string[];
  expires_at: string | null;
  revoked: boolean;
  created_at: string;
  last_used_at: string | null;
}

export interface AuditLogEntry {
  id: number;
  timestamp: string;
  actor: string;
  actor_type: string;
  action: string;
  resource: string;
  status: string;
  ip: string;
  details: Record<string, unknown>;
}

export interface PlatformInfo {
  version: string;
  git_commit: string;
  db_path: string;
  db_size_kb: number;
  snapshots_count: number;
  snapshots: { name: string; size_kb: number; created_at: string }[];
}
