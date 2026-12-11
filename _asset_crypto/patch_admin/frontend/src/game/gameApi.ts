import type { AnnouncementOut, GameEventOut, GameServerOut, PlayerMailOut, PlayerOut } from "../types";

const PLAYER_TOKEN_KEY = "pmac_player_token";

export function getPlayerToken(): string | null {
  return localStorage.getItem(PLAYER_TOKEN_KEY);
}
export function setPlayerToken(tok: string | null): void {
  if (tok) localStorage.setItem(PLAYER_TOKEN_KEY, tok);
  else localStorage.removeItem(PLAYER_TOKEN_KEY);
}

export interface PlayerAuthResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  player: PlayerOut;
}

export interface MonsterOut {
  id: number;
  species_id: string;
  nickname: string;
  element: "fire" | "water" | "grass" | "electric" | "light";
  rarity: "R" | "SR" | "SSR" | "UR";
  level: number;
  exp: number;
  hp: number;
  atk: number;
  defense: number;
  speed: number;
  is_in_team: boolean;
  skill: string;
  color: string;
  power: number;
}

export interface StageCfg {
  stage: number;
  name: string;
  enemy_id: string;
  enemy_lv: number;
  gold: number;
  diamonds: number;
  exp: number;
}

export interface CatalogResponse {
  species: {
    id: string;
    name: string;
    element: MonsterOut["element"];
    rarity: MonsterOut["rarity"];
    hp: number;
    atk: number;
    def: number;
    spd: number;
    skill: string;
    starter: boolean;
    color: string;
  }[];
  stages: StageCfg[];
  summon_cost_1: number;
  summon_cost_5: number;
}

export interface BattleTurn {
  turn: number;
  attacker: string;
  defender: string;
  skill: string;
  damage: number;
  effectiveness: "super" | "normal" | "resist";
  defender_hp_left: number;
  defender_max_hp: number;
}

export interface BattleResponse {
  stage: number;
  stage_name: string;
  victory: boolean;
  enemy_name: string;
  enemy_element: string;
  enemy_rarity: string;
  enemy_level: number;
  turns: BattleTurn[];
  reward_gold: number;
  reward_diamonds: number;
  reward_exp: number;
  player_level: number;
  diamonds: number;
  gold: number;
}

export interface CdnLatest {
  version: string;
  channel: string;
  file_count: number;
  total_enc_bytes: number;
  key_ids: number[];
  manifest_json_url: string;
  files_base_url: string;
}

export interface PmacProbeResult {
  sample_path: string;
  magic: string;
  version: number;
  mode: string;
  key_id: number;
  plain_size: number;
  http_status: number;
}

export interface NativeBridgeInfo {
  platform: string;
  package: string;
  app_version: string;
  abi: string;
  server_url: string;
  pmac_loaded: boolean;
  active_key_id: number;
  dev_key: boolean;
}

export interface NativeDecryptProbeResult {
  ok: boolean;
  sample_path: string;
  abi?: string;
  version?: number;
  key_id?: number;
  mode?: string;
  enc_size?: number;
  plain_size?: number;
  tag_verified?: boolean;
  decrypted_sha256_prefix?: string;
  elapsed_ms?: number;
  http_status?: number;
  error?: string;
}

interface PokeMewNativeWindow extends Window {
  PokeMewNative?: {
    getNativeInfo: () => string;
    openServerSettings: () => void;
    retryLoad: () => void;
    probeCdnAsset: (url: string) => string;
  };
}

export function getNativeBridge(): PokeMewNativeWindow["PokeMewNative"] | null {
  return (window as PokeMewNativeWindow).PokeMewNative ?? null;
}

export function getNativeBridgeInfo(): NativeBridgeInfo | null {
  const nb = getNativeBridge();
  if (!nb) return null;
  try {
    return JSON.parse(nb.getNativeInfo()) as NativeBridgeInfo;
  } catch {
    return null;
  }
}

async function greq<T>(path: string, init: RequestInit = {}): Promise<T> {
  const tok = getPlayerToken();
  const headers = new Headers(init.headers);
  if (tok) headers.set("Authorization", `Bearer ${tok}`);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, { ...init, headers });
  if (res.status === 401 && !path.includes("/auth/login") && !path.includes("/auth/register")) {
    setPlayerToken(null);
    window.dispatchEvent(new Event("pmac:player_unauth"));
  }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const d = await res.json();
      if (typeof d?.detail === "string") msg = d.detail;
    } catch {
      /* ignore */
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export const gameApi = {
  servers: (channel = "prod") => greq<GameServerOut[]>(`/api/game/servers?channel=${encodeURIComponent(channel)}`),
  announcements: (serverCode = "") =>
    greq<AnnouncementOut[]>(`/api/game/announcements${serverCode ? `?server_code=${encodeURIComponent(serverCode)}` : ""}`),
  events: (serverCode = "") =>
    greq<GameEventOut[]>(`/api/game/events${serverCode ? `?server_code=${encodeURIComponent(serverCode)}` : ""}`),
  catalog: () => greq<CatalogResponse>("/api/game/catalog"),

  register: (payload: { username: string; password: string; nickname?: string; server_code: string }) =>
    greq<PlayerAuthResponse>("/api/game/auth/register", { method: "POST", body: JSON.stringify(payload) }),
  login: (username: string, password: string) =>
    greq<PlayerAuthResponse>("/api/game/auth/login", { method: "POST", body: JSON.stringify({ username, password }) }),
  me: () => greq<PlayerOut>("/api/game/auth/me"),

  redeemGiftcode: (code: string) =>
    greq<{ code: string; title: string; mail_id: number; message: string }>("/api/game/giftcodes/redeem", {
      method: "POST",
      body: JSON.stringify({ code }),
    }),
  listMail: () => greq<PlayerMailOut[]>("/api/game/mail"),
  claimMail: (mailId: number) =>
    greq<{ mail_id: number; diamonds: number; gold: number; already_claimed: boolean }>(
      `/api/game/mail/${mailId}/claim`,
      { method: "POST" }
    ),

  listMonsters: () => greq<MonsterOut[]>("/api/game/monsters"),
  claimStarter: (species_id: "ignis_cub" | "aqua_fin" | "leaf_sprout") =>
    greq<MonsterOut>("/api/game/monsters/starter", { method: "POST", body: JSON.stringify({ species_id }) }),
  summon: (count: 1 | 5) =>
    greq<{ summoned: MonsterOut[]; diamonds_left: number; cost_diamonds: number }>("/api/game/monsters/summon", {
      method: "POST",
      body: JSON.stringify({ count }),
    }),
  levelUp: (monsterId: number) =>
    greq<{ monster: MonsterOut; gold_left: number; gold_spent: number }>(`/api/game/monsters/${monsterId}/levelup`, {
      method: "POST",
    }),
  toggleTeam: (monsterId: number, is_in_team: boolean) =>
    greq<MonsterOut>(`/api/game/monsters/${monsterId}/team`, {
      method: "PATCH",
      body: JSON.stringify({ is_in_team }),
    }),
  fight: (stage: number) =>
    greq<BattleResponse>("/api/game/battle/fight", { method: "POST", body: JSON.stringify({ stage }) }),

  // Live PMAC v1 CDN check
  cdnLatest: async (channel = "prod"): Promise<CdnLatest | null> => {
    const res = await fetch(`/cdn/channels/${encodeURIComponent(channel)}/latest.json`);
    if (!res.ok) return null;
    return (await res.json()) as CdnLatest;
  },
  probePmacAsset: async (latest: CdnLatest): Promise<PmacProbeResult> => {
    const mRes = await fetch(latest.manifest_json_url);
    const manifest = (await mRes.json()) as { files: { path: string }[] };
    const sample = manifest.files[0]?.path;
    if (!sample) throw new Error("Release không có file nào");
    const fRes = await fetch(
      `${latest.files_base_url}/${sample.split("/").map(encodeURIComponent).join("/")}`,
      { headers: { Range: "bytes=0-39" } }
    );
    const buf = await fRes.arrayBuffer();
    const dv = new DataView(buf);
    const magic = String.fromCharCode(dv.getUint8(0), dv.getUint8(1), dv.getUint8(2), dv.getUint8(3));
    const version = dv.getUint8(4);
    const flags = dv.getUint8(5);
    const key_id = dv.getUint16(6, true);
    const plain_size = Number(dv.getBigUint64(8, true));
    return {
      sample_path: sample,
      magic,
      version,
      mode: (flags & 1) ? "head-16k" : "full",
      key_id,
      plain_size,
      http_status: fRes.status,
    };
  },
  probePmacAssetNative: async (latest: CdnLatest): Promise<NativeDecryptProbeResult> => {
    const nb = getNativeBridge();
    if (!nb) throw new Error("Chỉ khả dụng trong ứng dụng Android APK");
    const mRes = await fetch(latest.manifest_json_url);
    const manifest = (await mRes.json()) as { files: { path: string; enc_size?: number }[] };
    const chosen =
      manifest.files.find((f) => (f.enc_size ?? 0) > 0 && (f.enc_size ?? 0) <= 512 * 1024) ??
      manifest.files[0];
    if (!chosen) throw new Error("Release không có file nào");
    const relUrl = `${latest.files_base_url}/${chosen.path.split("/").map(encodeURIComponent).join("/")}`;
    const raw = nb.probeCdnAsset(relUrl);
    const parsed = JSON.parse(raw) as NativeDecryptProbeResult;
    return { ...parsed, sample_path: chosen.path };
  },
};
