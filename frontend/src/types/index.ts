export type TabId =
  | "overview"
  | "coolify"
  | "docker"
  | "workloads"
  | "terminal"
  | "ai"
  | "ops"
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
  kind: "application" | "service";
  fqdn: string;
  git_repository: string;
  git_branch: string;
  status: string;
  build_pack: string;
  last_deploy_at: string;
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
  description: string;
  status: "running" | "idle" | "stopped" | "error";
  last_run: string | null;
  auto_restart: boolean;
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
    schedule: string;
    command: string;
    last_run: string;
    last_status: string;
    last_size_mb: number;
    retention_days: number;
    history: { timestamp: string; status: string; size_mb: number; duration_s: number }[];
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
