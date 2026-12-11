export interface UserOut {
  id: number;
  username: string;
  role: "admin" | "operator" | "viewer";
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: UserOut;
}

export interface KeyOut {
  key_id: number;
  fingerprint_short: string;
  fingerprint: string;
  is_active: boolean;
  note: string;
  created_at: string;
  asset_count: number;
}

export interface ChannelOut {
  name: string;
  description: string;
  active_version: string | null;
  previous_version: string | null;
  active_file_count: number;
  active_enc_bytes: number;
  updated_by: string;
  updated_at: string;
}

export interface ReleaseOut {
  id: number;
  version: string;
  status: "draft" | "published" | "archived";
  min_client_version: string;
  notes: string;
  parent_version: string | null;
  file_count: number;
  total_plain_bytes: number;
  total_enc_bytes: number;
  created_by: string;
  created_at: string;
  published_at: string | null;
  active_channels: string[];
  key_ids: number[];
}

export interface AssetOut {
  id: number;
  rel_path: string;
  key_id: number;
  flags: number;
  mode_name: string;
  plain_size: number;
  plain_md5: string;
  enc_size: number;
  enc_md5: string;
  nonce_hex: string;
  blob_sha256: string;
  updated_at: string;
}

export interface AssetListResponse {
  version: string;
  total: number;
  page: number;
  page_size: number;
  items: AssetOut[];
}

export interface UploadBatchResponse {
  version: string;
  uploaded: number;
  skipped_already_encrypted_imported: number;
  errors: string[];
  items: AssetOut[];
}

export interface ImportDirResponse {
  version: string;
  source_dir: string;
  imported: number;
  encrypted_new: number;
  reused_pmac: number;
  total_enc_bytes: number;
  errors: string[];
}

export interface InspectResult {
  filename: string;
  kind: "pmac_valid" | "pmac_invalid" | "legacy_cryptopp" | "plain";
  disk_size: number;
  version?: number | null;
  mode_name?: string | null;
  key_id?: number | null;
  plain_size?: number | null;
  nonce_hex?: string | null;
  detail: string;
}

export interface DiffItem {
  rel_path: string;
  change: "added" | "modified" | "removed";
  old_enc_size?: number | null;
  new_enc_size?: number | null;
  old_enc_md5?: string | null;
  new_enc_md5?: string | null;
  new_key_id?: number | null;
}

export interface ReleaseDiffResponse {
  from_version: string;
  to_version: string;
  added_count: number;
  modified_count: number;
  removed_count: number;
  download_bytes: number;
  items: DiffItem[];
}

export interface AuditLogOut {
  id: number;
  actor: string;
  action: string;
  target: string;
  detail: string;
  ip_address: string;
  created_at: string;
}

export interface AuditLogListResponse {
  total: number;
  page: number;
  page_size: number;
  items: AuditLogOut[];
}

export interface DashboardStats {
  crypto_backend: string;
  database_dialect: string;
  active_key_id: number;
  total_keys: number;
  total_releases: number;
  published_releases: number;
  draft_releases: number;
  total_asset_refs: number;
  logical_enc_bytes: number;
  unique_blobs: number;
  disk_blob_bytes: number;
  dedup_saved_bytes: number;
  channels: ChannelOut[];
  extension_breakdown: Record<string, number>;
  recent_logs: AuditLogOut[];
}

export interface ReencryptResult {
  version: string;
  target_key_id: number;
  reencrypted: number;
  already_on_target: number;
  total_assets: number;
}

export interface GcResult {
  removed_blobs: number;
  freed_bytes: number;
  remaining_blobs: number;
}

// ---- Phase 2: LiveOps & GM ----

export interface LiveOpsSummary {
  total_servers: number;
  online_servers: number;
  total_online_players: number;
  active_announcements: number;
  active_giftcodes: number;
  total_redemptions: number;
  active_events: number;
  total_players: number;
  banned_players: number;
  unclaimed_mails: number;
}

export interface GameServerOut {
  id: number;
  server_code: string;
  name: string;
  host: string;
  port: number;
  channel: string;
  status: "online" | "maintenance" | "full" | "hidden";
  badge: "none" | "new" | "hot" | "recommend";
  sort_order: number;
  online_count: number;
  max_players: number;
  maintenance_message: string;
  opened_at: string;
  updated_at: string;
}

export interface AnnouncementOut {
  id: number;
  title: string;
  content: string;
  category: "notice" | "event" | "maintenance" | "urgent";
  server_scope: string;
  priority: number;
  is_pinned: boolean;
  is_active: boolean;
  starts_at: string | null;
  ends_at: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface GiftCodeOut {
  id: number;
  code: string;
  title: string;
  batch_tag: string;
  rewards_json: string;
  max_uses: number;
  used_count: number;
  per_player_limit: number;
  server_scope: string;
  is_active: boolean;
  expires_at: string | null;
  created_by: string;
  created_at: string;
}

export interface GiftCodeListResponse {
  total: number;
  page: number;
  page_size: number;
  items: GiftCodeOut[];
}

export interface GiftCodeBatchResponse {
  batch_tag: string;
  created: number;
  codes: string[];
}

export interface GameEventOut {
  id: number;
  event_key: string;
  title: string;
  event_type: "top_power" | "login_bonus" | "x2_drop" | "recharge" | "gacha_rate_up" | "custom";
  description: string;
  config_json: string;
  server_scope: string;
  status: "draft" | "active" | "paused" | "ended";
  priority: number;
  starts_at: string | null;
  ends_at: string | null;
  created_by: string;
  updated_at: string;
}

export interface PlayerOut {
  id: number;
  uid: string;
  username: string;
  nickname: string;
  email: string;
  server_code: string;
  level: number;
  vip_level: number;
  diamonds: number;
  gold: number;
  status: "active" | "banned";
  ban_reason: string;
  banned_until: string | null;
  created_at: string;
  last_login_at: string | null;
}

export interface PlayerListResponse {
  total: number;
  page: number;
  page_size: number;
  items: PlayerOut[];
}

export interface PlayerMailOut {
  id: number;
  player_id: number;
  title: string;
  content: string;
  attachments_json: string;
  sender: string;
  is_read: boolean;
  is_claimed: boolean;
  claimed_at: string | null;
  expires_at: string | null;
  created_at: string;
}

export interface SendMailResponse {
  delivered_count: number;
  target_mode: string;
  title: string;
}
