import type {
  AnnouncementOut,
  AssetListResponse,
  AuditLogListResponse,
  ChannelOut,
  DashboardStats,
  GameEventOut,
  GameServerOut,
  GcResult,
  GiftCodeBatchResponse,
  GiftCodeListResponse,
  GiftCodeOut,
  ImportDirResponse,
  InspectResult,
  KeyOut,
  LiveOpsSummary,
  PlayerListResponse,
  PlayerMailOut,
  PlayerOut,
  ReencryptResult,
  ReleaseDiffResponse,
  ReleaseOut,
  SendMailResponse,
  TokenResponse,
  UploadBatchResponse,
  UserOut,
} from "./types";

const TOKEN_KEY = "pmac_admin_token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val.toFixed(idx === 0 ? 0 : val >= 100 ? 1 : 2)} ${units[idx]}`;
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("vi-VN", {
      hour12: false,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return iso;
  }
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(path, { ...init, headers });
  if (res.status === 401 && path !== "/api/auth/login") {
    setToken(null);
    window.dispatchEvent(new Event("pmac:unauthorized"));
  }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") msg = data.detail;
      else if (Array.isArray(data?.detail)) msg = data.detail.map((d: { msg?: string }) => d.msg).join("; ");
    } catch {
      const txt = await res.text();
      if (txt) msg = txt.slice(0, 200);
    }
    throw new Error(msg);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export async function downloadWithAuth(path: string, fallbackName: string): Promise<void> {
  const token = getToken();
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(path, { headers });
  if (!res.ok) {
    throw new Error(`Tải thất bại (HTTP ${res.status})`);
  }
  const blob = await res.blob();
  const disp = res.headers.get("Content-Disposition") || "";
  const match = disp.match(/filename="([^"]+)"/);
  const filename = match ? match[1] : fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export const api = {
  // Auth
  login: (username: string, password: string) =>
    req<TokenResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  me: () => req<UserOut>("/api/auth/me"),
  changePassword: (current_password: string, new_password: string) =>
    req<void>("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    }),
  listUsers: () => req<UserOut[]>("/api/auth/users"),
  createUser: (username: string, password: string, role: "admin" | "operator" | "viewer") =>
    req<UserOut>("/api/auth/users", {
      method: "POST",
      body: JSON.stringify({ username, password, role }),
    }),

  // Dashboard & Audit
  stats: () => req<DashboardStats>("/api/dashboard/stats"),
  channels: () => req<ChannelOut[]>("/api/channels"),
  auditLogs: (params: { action?: string; actor?: string; page?: number; page_size?: number }) => {
    const qs = new URLSearchParams();
    if (params.action) qs.set("action", params.action);
    if (params.actor) qs.set("actor", params.actor);
    qs.set("page", String(params.page ?? 1));
    qs.set("page_size", String(params.page_size ?? 40));
    return req<AuditLogListResponse>(`/api/audit-logs?${qs}`);
  },
  gcStorage: () => req<GcResult>("/api/storage/gc", { method: "POST" }),

  // Keys
  listKeys: () => req<KeyOut[]>("/api/keys"),
  rotateKey: (note: string, key_id?: number) =>
    req<KeyOut>("/api/keys/rotate", {
      method: "POST",
      body: JSON.stringify({ note, key_id: key_id ?? null }),
    }),
  activateKey: (keyId: number) => req<KeyOut>(`/api/keys/${keyId}/activate`, { method: "POST" }),
  exportHeader: () => downloadWithAuth("/api/keys/export-header", "pmac_key_gen.h"),
  reencryptRelease: (
    version: string,
    payload: { target_key_id?: number; mode: "full" | "head"; nonce_mode: "deterministic" | "random" }
  ) =>
    req<ReencryptResult>(`/api/keys/reencrypt/${encodeURIComponent(version)}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Releases
  listReleases: () => req<ReleaseOut[]>("/api/releases"),
  createRelease: (payload: {
    version: string;
    min_client_version: string;
    notes: string;
    clone_from?: string | null;
  }) =>
    req<ReleaseOut>("/api/releases", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteRelease: (version: string) =>
    req<void>(`/api/releases/${encodeURIComponent(version)}`, { method: "DELETE" }),
  publishRelease: (version: string, channel: string, notes?: string) =>
    req<ChannelOut>(`/api/releases/${encodeURIComponent(version)}/publish`, {
      method: "POST",
      body: JSON.stringify({ channel, notes: notes || null }),
    }),
  rollbackChannel: (channel: string, target_version?: string) =>
    req<ChannelOut>(`/api/channels/${encodeURIComponent(channel)}/rollback`, {
      method: "POST",
      body: JSON.stringify({ target_version: target_version || null }),
    }),
  diffReleases: (toVersion: string, fromVersion: string) =>
    req<ReleaseDiffResponse>(
      `/api/releases/${encodeURIComponent(toVersion)}/diff/${encodeURIComponent(fromVersion)}`
    ),

  // Assets
  listAssets: (
    version: string,
    params: { q?: string; ext?: string; key_id?: number | null; page?: number; page_size?: number }
  ) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.ext) qs.set("ext", params.ext);
    if (params.key_id != null) qs.set("key_id", String(params.key_id));
    qs.set("page", String(params.page ?? 1));
    qs.set("page_size", String(params.page_size ?? 50));
    return req<AssetListResponse>(`/api/releases/${encodeURIComponent(version)}/assets?${qs}`);
  },
  uploadAssets: (
    version: string,
    files: File[],
    opts: {
      relPaths?: string[];
      prefix?: string;
      mode: "full" | "head";
      nonce_mode: "deterministic" | "random";
      key_id?: number | null;
    }
  ) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    if (opts.relPaths && opts.relPaths.length === files.length) {
      fd.append("rel_paths_json", JSON.stringify(opts.relPaths));
    }
    fd.append("prefix", opts.prefix ?? "");
    fd.append("mode", opts.mode);
    fd.append("nonce_mode", opts.nonce_mode);
    if (opts.key_id != null) fd.append("key_id", String(opts.key_id));
    return req<UploadBatchResponse>(
      `/api/releases/${encodeURIComponent(version)}/assets/upload`,
      { method: "POST", body: fd }
    );
  },
  uploadZip: (
    version: string,
    archive: File,
    opts: {
      prefix?: string;
      mode: "full" | "head";
      nonce_mode: "deterministic" | "random";
      key_id?: number | null;
    }
  ) => {
    const fd = new FormData();
    fd.append("archive", archive);
    fd.append("prefix", opts.prefix ?? "");
    fd.append("mode", opts.mode);
    fd.append("nonce_mode", opts.nonce_mode);
    if (opts.key_id != null) fd.append("key_id", String(opts.key_id));
    return req<UploadBatchResponse>(
      `/api/releases/${encodeURIComponent(version)}/assets/upload-zip`,
      { method: "POST", body: fd }
    );
  },
  importDir: (
    version: string,
    payload: {
      source_dir: string;
      prefix?: string;
      mode: "full" | "head";
      nonce_mode: "deterministic" | "random";
      key_id?: number | null;
      include_obb?: boolean;
    }
  ) =>
    req<ImportDirResponse>(
      `/api/releases/${encodeURIComponent(version)}/assets/import-dir`,
      { method: "POST", body: JSON.stringify(payload) }
    ),
  deleteAsset: (version: string, relPath: string) =>
    req<void>(
      `/api/releases/${encodeURIComponent(version)}/assets/${relPath
        .split("/")
        .map(encodeURIComponent)
        .join("/")}`,
      { method: "DELETE" }
    ),
  inspectFile: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<InspectResult>("/api/assets/inspect", { method: "POST", body: fd });
  },

  // ---- Phase 2: LiveOps & GM ----
  liveopsSummary: () => req<LiveOpsSummary>("/api/liveops/summary"),

  listServers: () => req<GameServerOut[]>("/api/liveops/servers"),
  createServer: (payload: {
    server_code: string;
    name: string;
    host: string;
    port: number;
    channel: string;
    status: GameServerOut["status"];
    badge: GameServerOut["badge"];
    sort_order?: number;
    max_players?: number;
    maintenance_message?: string;
  }) => req<GameServerOut>("/api/liveops/servers", { method: "POST", body: JSON.stringify(payload) }),
  updateServer: (id: number, payload: Partial<GameServerOut>) =>
    req<GameServerOut>(`/api/liveops/servers/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteServer: (id: number) => req<void>(`/api/liveops/servers/${id}`, { method: "DELETE" }),

  listAnnouncements: () => req<AnnouncementOut[]>("/api/liveops/announcements"),
  createAnnouncement: (payload: {
    title: string;
    content: string;
    category: AnnouncementOut["category"];
    server_scope: string;
    priority: number;
    is_pinned: boolean;
    is_active: boolean;
    starts_at?: string | null;
    ends_at?: string | null;
  }) => req<AnnouncementOut>("/api/liveops/announcements", { method: "POST", body: JSON.stringify(payload) }),
  updateAnnouncement: (id: number, payload: Partial<AnnouncementOut>) =>
    req<AnnouncementOut>(`/api/liveops/announcements/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteAnnouncement: (id: number) => req<void>(`/api/liveops/announcements/${id}`, { method: "DELETE" }),

  listGiftcodes: (params: { q?: string; batch_tag?: string; page?: number; page_size?: number }) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.batch_tag) qs.set("batch_tag", params.batch_tag);
    qs.set("page", String(params.page ?? 1));
    qs.set("page_size", String(params.page_size ?? 50));
    return req<GiftCodeListResponse>(`/api/liveops/giftcodes?${qs}`);
  },
  createGiftcode: (payload: {
    code: string;
    title: string;
    batch_tag?: string;
    rewards_json: string;
    max_uses: number;
    per_player_limit: number;
    server_scope: string;
    expires_at?: string | null;
  }) => req<GiftCodeOut>("/api/liveops/giftcodes", { method: "POST", body: JSON.stringify(payload) }),
  generateGiftcodeBatch: (payload: {
    prefix: string;
    count: number;
    random_length: number;
    title: string;
    batch_tag?: string;
    rewards_json: string;
    max_uses: number;
    per_player_limit: number;
    server_scope: string;
    expires_at?: string | null;
  }) => req<GiftCodeBatchResponse>("/api/liveops/giftcodes/batch", { method: "POST", body: JSON.stringify(payload) }),
  toggleGiftcode: (id: number, is_active: boolean) =>
    req<GiftCodeOut>(`/api/liveops/giftcodes/${id}/toggle`, {
      method: "PATCH",
      body: JSON.stringify({ is_active }),
    }),
  deleteGiftcode: (id: number) => req<void>(`/api/liveops/giftcodes/${id}`, { method: "DELETE" }),
  exportGiftcodesCsv: (batch_tag?: string) => {
    const qs = batch_tag ? `?batch_tag=${encodeURIComponent(batch_tag)}` : "";
    return downloadWithAuth(`/api/liveops/giftcodes/export.csv${qs}`, `giftcodes_${batch_tag || "all"}.csv`);
  },

  listEvents: () => req<GameEventOut[]>("/api/liveops/events"),
  createEvent: (payload: {
    event_key: string;
    title: string;
    event_type: GameEventOut["event_type"];
    description: string;
    config_json: string;
    server_scope: string;
    status: GameEventOut["status"];
    priority: number;
    starts_at?: string | null;
    ends_at?: string | null;
  }) => req<GameEventOut>("/api/liveops/events", { method: "POST", body: JSON.stringify(payload) }),
  updateEvent: (id: number, payload: Partial<GameEventOut>) =>
    req<GameEventOut>(`/api/liveops/events/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteEvent: (id: number) => req<void>(`/api/liveops/events/${id}`, { method: "DELETE" }),

  listPlayers: (params: { q?: string; server_code?: string; status?: string; page?: number; page_size?: number }) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.server_code) qs.set("server_code", params.server_code);
    if (params.status) qs.set("status", params.status);
    qs.set("page", String(params.page ?? 1));
    qs.set("page_size", String(params.page_size ?? 40));
    return req<PlayerListResponse>(`/api/liveops/players?${qs}`);
  },
  createPlayer: (payload: {
    username: string;
    password: string;
    nickname?: string;
    email?: string;
    server_code: string;
  }) => req<PlayerOut>("/api/liveops/players", { method: "POST", body: JSON.stringify(payload) }),
  banPlayer: (id: number, reason: string, duration_hours?: number | null) =>
    req<PlayerOut>(`/api/liveops/players/${id}/ban`, {
      method: "POST",
      body: JSON.stringify({ reason, duration_hours: duration_hours ?? null }),
    }),
  unbanPlayer: (id: number) => req<PlayerOut>(`/api/liveops/players/${id}/unban`, { method: "POST" }),
  adjustPlayer: (
    id: number,
    payload: { level?: number; vip_level?: number; diamonds_delta?: number; gold_delta?: number; server_code?: string }
  ) => req<PlayerOut>(`/api/liveops/players/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  listPlayerMails: (id: number) => req<PlayerMailOut[]>(`/api/liveops/players/${id}/mails`),
  sendMail: (payload: {
    target_mode: "single" | "server" | "all";
    player_uid?: string | null;
    server_code?: string | null;
    title: string;
    content: string;
    attachments_json: string;
    sender?: string;
    expires_days?: number;
  }) => req<SendMailResponse>("/api/liveops/mail/send", { method: "POST", body: JSON.stringify(payload) }),
};
