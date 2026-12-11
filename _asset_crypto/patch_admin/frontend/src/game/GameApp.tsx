import { useEffect, useState, type FormEvent } from "react";
import {
  ArrowUpCircle,
  CalendarClock,
  CheckCircle2,
  Coins,
  Gem,
  Gift,
  LogOut,
  Mail,
  Megaphone,
  Server,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Swords,
  Users,
} from "lucide-react";
import type { AnnouncementOut, GameEventOut, GameServerOut, PlayerMailOut, PlayerOut } from "../types";
import {
  gameApi,
  getNativeBridge,
  getNativeBridgeInfo,
  getPlayerToken,
  setPlayerToken,
  type BattleResponse,
  type CatalogResponse,
  type CdnLatest,
  type MonsterOut,
  type NativeBridgeInfo,
  type NativeDecryptProbeResult,
  type PmacProbeResult,
} from "./gameApi";
import { ELEMENT_LABELS, MonsterArt } from "./MonsterArt";

type GameTab = "team" | "battle" | "summon" | "events";

export function GameApp() {
  const [player, setPlayer] = useState<PlayerOut | null>(null);
  const [servers, setServers] = useState<GameServerOut[]>([]);
  const [selectedSrv, setSelectedSrv] = useState("S1");
  const [cdnLatest, setCdnLatest] = useState<CdnLatest | null>(null);
  const [pmacProbe, setPmacProbe] = useState<PmacProbeResult | null>(null);
  const [nativeInfo] = useState<NativeBridgeInfo | null>(() => getNativeBridgeInfo());
  const [nativeProbe, setNativeProbe] = useState<NativeDecryptProbeResult | null>(null);

  // Auth form
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [nickname, setNickname] = useState("");
  const [authErr, setAuthErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // In-game state
  const [tab, setTab] = useState<GameTab>("team");
  const [catalog, setCatalog] = useState<CatalogResponse | null>(null);
  const [monsters, setMonsters] = useState<MonsterOut[]>([]);
  const [mails, setMails] = useState<PlayerMailOut[]>([]);
  const [notices, setNotices] = useState<AnnouncementOut[]>([]);
  const [events, setEvents] = useState<GameEventOut[]>([]);

  // Modals & results
  const [showNotices, setShowNotices] = useState(false);
  const [showMail, setShowMail] = useState(false);
  const [showGift, setShowGift] = useState(false);
  const [giftCode, setGiftCode] = useState("");
  const [summonResult, setSummonResult] = useState<MonsterOut[] | null>(null);
  const [battleResult, setBattleResult] = useState<BattleResponse | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  function showToast(msg: string) {
    setToast(msg);
    window.setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 4000);
  }

  async function loadPublicBootstrap() {
    try {
      const [srvs, latest, cat] = await Promise.all([
        gameApi.servers("prod"),
        gameApi.cdnLatest("prod"),
        gameApi.catalog(),
      ]);
      setServers(srvs);
      if (srvs.length > 0) setSelectedSrv(srvs[0].server_code);
      setCdnLatest(latest);
      setCatalog(cat);
    } catch {
      /* ignore */
    }
  }

  async function loadPlayerWorld(p: PlayerOut, openNoticesIfAny = false) {
    const [ms, ml, anns, evs] = await Promise.all([
      gameApi.listMonsters(),
      gameApi.listMail(),
      gameApi.announcements(p.server_code),
      gameApi.events(p.server_code),
    ]);
    setMonsters(ms);
    setMails(ml);
    setNotices(anns);
    setEvents(evs);
    if (openNoticesIfAny && anns.length > 0) {
      setShowNotices(true);
    }
  }

  useEffect(() => {
    void loadPublicBootstrap();
    const onUnauth = () => setPlayer(null);
    window.addEventListener("pmac:player_unauth", onUnauth);
    if (getPlayerToken()) {
      gameApi
        .me()
        .then((p) => {
          setPlayer(p);
          return loadPlayerWorld(p, false);
        })
        .catch(() => setPlayerToken(null));
    }
    return () => window.removeEventListener("pmac:player_unauth", onUnauth);
  }, []);

  async function handleProbePmac() {
    if (!cdnLatest) return;
    try {
      const res = await gameApi.probePmacAsset(cdnLatest);
      setPmacProbe(res);
      showToast(`Xác thực CDN OK: ${res.magic} v${res.version} (key #${res.key_id}, HTTP ${res.http_status})`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Probe CDN lỗi");
    }
  }

  async function handleProbeNativeDecrypt() {
    if (!cdnLatest) return;
    setBusy(true);
    try {
      const res = await gameApi.probePmacAssetNative(cdnLatest);
      setNativeProbe(res);
      if (res.ok) {
        showToast(
          `Native C11 giải mã OK: key #${res.key_id} (${res.plain_size?.toLocaleString("vi-VN")} B, ${res.elapsed_ms}ms)`
        );
      } else {
        showToast(res.error ?? "Native C11 giải mã thất bại");
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Lỗi gọi libpm_client_crypto.so");
    } finally {
      setBusy(false);
    }
  }

  async function handleAuth(e: FormEvent) {
    e.preventDefault();
    setAuthErr(null);
    setBusy(true);
    try {
      const res =
        authMode === "login"
          ? await gameApi.login(username.trim(), password)
          : await gameApi.register({
              username: username.trim(),
              password,
              nickname: nickname.trim() || undefined,
              server_code: selectedSrv,
            });
      setPlayerToken(res.access_token);
      setPlayer(res.player);
      await loadPlayerWorld(res.player, true);
      showToast(`Chào mừng ${res.player.nickname} (${res.player.uid}) vào cụm ${res.player.server_code}!`);
    } catch (err) {
      setAuthErr(err instanceof Error ? err.message : "Đăng nhập thất bại");
    } finally {
      setBusy(false);
    }
  }

  async function handlePickStarter(species_id: "ignis_cub" | "aqua_fin" | "leaf_sprout") {
    setBusy(true);
    try {
      const m = await gameApi.claimStarter(species_id);
      const updated = await gameApi.me();
      setPlayer(updated);
      setMonsters([m]);
      showToast(`Đã nhận ${m.nickname}! Tặng kèm quà khởi đầu vào túi.`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Lỗi chọn thú khởi đầu");
    } finally {
      setBusy(false);
    }
  }

  async function handleSummon(count: 1 | 5) {
    setBusy(true);
    try {
      const res = await gameApi.summon(count);
      setSummonResult(res.summoned);
      setPlayer((p) => (p ? { ...p, diamonds: res.diamonds_left } : p));
      setMonsters(await gameApi.listMonsters());
      showToast(`Triệu hồi thành công ${res.summoned.length} quái thú!`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Triệu hồi thất bại");
    } finally {
      setBusy(false);
    }
  }

  async function handleLevelUp(m: MonsterOut) {
    setBusy(true);
    try {
      const res = await gameApi.levelUp(m.id);
      setPlayer((p) => (p ? { ...p, gold: res.gold_left } : p));
      setMonsters((prev) => prev.map((x) => (x.id === m.id ? res.monster : x)));
      showToast(`${res.monster.nickname} lên Lv.${res.monster.level}!`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Nâng cấp thất bại");
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleTeam(m: MonsterOut) {
    try {
      const updated = await gameApi.toggleTeam(m.id, !m.is_in_team);
      setMonsters((prev) => prev.map((x) => (x.id === m.id ? updated : x)));
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không đổi được đội hình");
    }
  }

  async function handleFight(stage: number) {
    setBusy(true);
    try {
      const res = await gameApi.fight(stage);
      setBattleResult(res);
      setPlayer((p) => (p ? { ...p, level: res.player_level, diamonds: res.diamonds, gold: res.gold } : p));
      setMonsters(await gameApi.listMonsters());
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Chiến đấu lỗi");
    } finally {
      setBusy(false);
    }
  }

  async function handleRedeemGift(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await gameApi.redeemGiftcode(giftCode.trim());
      setGiftCode("");
      setShowGift(false);
      setMails(await gameApi.listMail());
      setShowMail(true);
      showToast(res.message);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Đổi mã thất bại");
    } finally {
      setBusy(false);
    }
  }

  async function handleClaimMail(mailId: number) {
    setBusy(true);
    try {
      const res = await gameApi.claimMail(mailId);
      setPlayer((p) => (p ? { ...p, diamonds: res.diamonds, gold: res.gold } : p));
      setMails(await gameApi.listMail());
      showToast(res.already_claimed ? "Thư này đã nhận trước đó" : "Đã nhận quà vào tài khoản!");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Nhận quà thất bại");
    } finally {
      setBusy(false);
    }
  }

  // ---- 1. LOGIN & SERVER SELECT SCREEN ----
  if (!player) {
    return (
      <div className="g-splash">
        <div className="g-splash-grid">
          <div className="g-card">
            <div className="g-row" style={{ marginBottom: 14 }}>
              <div className="g-avatar">PM</div>
              <div>
                <h1 style={{ margin: 0, fontSize: 22 }}>PokeMew World</h1>
                <div style={{ color: "var(--g-muted)", fontSize: 12.5 }}>
                  Client riêng kết nối trực tiếp Server &amp; CDN PMAC v1 của bạn
                </div>
              </div>
            </div>

            {/* Live PMAC CDN Patch Bar */}
            <div
              style={{
                background: "#090f1d",
                border: "1px solid var(--g-border)",
                borderRadius: 10,
                padding: 12,
                marginBottom: 14,
              }}
            >
              {nativeInfo && (
                <div
                  className="g-row"
                  style={{
                    justifyContent: "space-between",
                    marginBottom: 8,
                    paddingBottom: 8,
                    borderBottom: "1px solid var(--g-border)",
                  }}
                >
                  <span className="g-row mono" style={{ fontSize: 11.5, color: "#a5b4fc" }}>
                    <Smartphone size={14} />
                    APK {nativeInfo.abi} &middot; {nativeInfo.pmac_loaded ? `PMAC Key #${nativeInfo.active_key_id}` : "PMAC off"}
                  </span>
                  <button
                    className="g-btn g-btn-sm"
                    type="button"
                    onClick={() => getNativeBridge()?.openServerSettings()}
                  >
                    <Server size={13} /> Đổi Server
                  </button>
                </div>
              )}
              <div className="g-row" style={{ justifyContent: "space-between", marginBottom: 6, flexWrap: "wrap", gap: 6 }}>
                <span className="g-row" style={{ fontSize: 12.5, fontWeight: 700, color: "var(--g-green)" }}>
                  <ShieldCheck size={15} />
                  {cdnLatest
                    ? `Patch CDN v${cdnLatest.version} · ${cdnLatest.file_count.toLocaleString("vi-VN")} asset PMAC`
                    : "Chưa publish bản patch lên kênh prod"}
                </span>
                {cdnLatest && (
                  <div className="g-row" style={{ gap: 6 }}>
                    <button className="g-btn g-btn-sm" onClick={() => void handleProbePmac()}>
                      Kiểm tra PMAC
                    </button>
                    {nativeInfo?.pmac_loaded && (
                      <button
                        className="g-btn g-btn-sm g-btn-green"
                        disabled={busy}
                        onClick={() => void handleProbeNativeDecrypt()}
                      >
                        Giải mã Native C11
                      </button>
                    )}
                  </div>
                )}
              </div>
              {pmacProbe && (
                <div className="mono" style={{ fontSize: 11.5, color: "#7dd3fc" }}>
                  HTTP {pmacProbe.http_status} Range(0-39) · magic="{pmacProbe.magic}" v{pmacProbe.version} ·{" "}
                  key_id=#{pmacProbe.key_id} · {pmacProbe.mode} · {pmacProbe.sample_path}
                </div>
              )}
              {nativeProbe && (
                <div
                  className="mono"
                  style={{
                    fontSize: 11.5,
                    marginTop: 4,
                    color: nativeProbe.ok ? "#34d399" : "#fb7185",
                  }}
                >
                  {nativeProbe.ok
                    ? `Native C11 TAG_OK (${nativeProbe.abi}) · key #${nativeProbe.key_id} · ${nativeProbe.plain_size?.toLocaleString("vi-VN")} B · sha256:${nativeProbe.decrypted_sha256_prefix}... · ${nativeProbe.elapsed_ms}ms · ${nativeProbe.sample_path}`
                    : `Native C11 ERROR: ${nativeProbe.error}`}
                </div>
              )}
            </div>

            {/* Server List */}
            <div style={{ fontSize: 12, fontWeight: 700, color: "var(--g-muted)", marginBottom: 8 }}>
              CHỌN CỤM MÁY CHỦ ({servers.length})
            </div>
            {servers.length === 0 ? (
              <div style={{ color: "var(--g-muted)", fontSize: 13 }}>Đang tải danh sách máy chủ...</div>
            ) : (
              servers.map((s) => (
                <div
                  key={s.id}
                  className={`g-srv-item${selectedSrv === s.server_code ? " selected" : ""}`}
                  onClick={() => setSelectedSrv(s.server_code)}
                >
                  <div>
                    <div style={{ fontWeight: 700 }}>
                      {s.name}{" "}
                      {s.badge !== "none" && (
                        <span className="g-badge r-UR" style={{ marginLeft: 6 }}>
                          {s.badge.toUpperCase()}
                        </span>
                      )}
                    </div>
                    <div className="mono" style={{ fontSize: 11.5, color: "var(--g-muted)" }}>
                      {s.server_code} &middot; {s.host}:{s.port}
                    </div>
                  </div>
                  <span
                    className="g-badge"
                    style={{
                      background: s.status === "online" ? "rgba(52,211,153,0.18)" : "rgba(251,191,36,0.2)",
                      color: s.status === "online" ? "#34d399" : "#fbbf24",
                    }}
                  >
                    {s.status.toUpperCase()}
                  </span>
                </div>
              ))
            )}
          </div>

          <div className="g-card">
            <div className="g-row" style={{ marginBottom: 14 }}>
              <button
                type="button"
                className={`g-btn ${authMode === "login" ? "g-btn-primary" : ""}`}
                style={{ flex: 1 }}
                onClick={() => { setAuthMode("login"); setAuthErr(null); }}
              >
                Đăng nhập
              </button>
              <button
                type="button"
                className={`g-btn ${authMode === "register" ? "g-btn-primary" : ""}`}
                style={{ flex: 1 }}
                onClick={() => { setAuthMode("register"); setAuthErr(null); }}
              >
                Đăng ký mới
              </button>
            </div>

            <form onSubmit={handleAuth} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div>
                <div style={{ fontSize: 12, color: "var(--g-muted)", marginBottom: 4 }}>Tên tài khoản (Username)</div>
                <input
                  className="g-input mono"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="Nhập tài khoản đã tạo trong Admin..."
                  required
                />
              </div>
              <div>
                <div style={{ fontSize: 12, color: "var(--g-muted)", marginBottom: 4 }}>Mật khẩu</div>
                <input
                  className="g-input"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Nhập mật khẩu"
                  required
                />
              </div>
              {authMode === "register" && (
                <div>
                  <div style={{ fontSize: 12, color: "var(--g-muted)", marginBottom: 4 }}>
                    Tên nhân vật (Server: <code>{selectedSrv}</code>)
                  </div>
                  <input
                    className="g-input"
                    value={nickname}
                    onChange={(e) => setNickname(e.target.value)}
                    placeholder="Tên hiển thị trong game"
                  />
                </div>
              )}

              {authErr && (
                <div style={{ color: "var(--g-rose)", fontSize: 12.5, fontWeight: 600 }}>
                  {authErr}
                </div>
              )}

              <button className="g-btn g-btn-primary" style={{ padding: "11px 14px" }} disabled={busy}>
                {busy ? "Đang kết nối..." : authMode === "login" ? "Vào Game Ngay" : "Tạo Tài Khoản & Vào Game"}
              </button>
            </form>

            <div style={{ marginTop: 14, fontSize: 12, color: "var(--g-muted)", textAlign: "center" }}>
              Quản trị viên? <a href="/" style={{ color: "var(--g-cyan)" }}>Mở trang Web Admin &rarr;</a>
            </div>
          </div>
        </div>
        {toast && <div className="g-toast">{toast}</div>}
      </div>
    );
  }

  const unclaimedCount = mails.filter((m) => !m.is_claimed).length;
  const teamMonsters = monsters.filter((m) => m.is_in_team);
  const totalPower = teamMonsters.reduce((acc, m) => acc + m.power, 0);

  return (
    <div className="g-container">
      {/* Top Game HUD */}
      <div className="g-hud">
        <div className="g-profile">
          <div className="g-avatar">{player.nickname.slice(0, 2).toUpperCase()}</div>
          <div>
            <div className="g-row" style={{ gap: 6 }}>
              <strong style={{ fontSize: 15 }}>{player.nickname}</strong>
              <span className="g-badge r-SSR mono">Lv.{player.level}</span>
              <span className="g-badge r-SR mono">VIP {player.vip_level}</span>
              <span className="g-badge r-R mono">{player.server_code}</span>
            </div>
            <div className="mono" style={{ fontSize: 11.5, color: "var(--g-muted)" }}>
              UID: {player.uid} &middot; Lực chiến đội: <strong style={{ color: "var(--g-gold)" }}>{totalPower.toLocaleString("vi-VN")}</strong>
            </div>
          </div>
        </div>

        <div className="g-res-bar">
          <span className="g-res-pill" style={{ color: "#7dd3fc" }}>
            <Gem size={15} /> {player.diamonds.toLocaleString("vi-VN")}
          </span>
          <span className="g-res-pill" style={{ color: "#fde047" }}>
            <Coins size={15} /> {player.gold.toLocaleString("vi-VN")}
          </span>
          <button className="g-btn g-btn-sm" style={{ position: "relative" }} onClick={() => setShowMail(true)}>
            <Mail size={14} /> Thư
            {unclaimedCount > 0 && <span className="g-dot">{unclaimedCount}</span>}
          </button>
          <button className="g-btn g-btn-sm g-btn-gold" onClick={() => setShowGift(true)}>
            <Gift size={14} /> Giftcode
          </button>
          <button className="g-btn g-btn-sm" onClick={() => setShowNotices(true)}>
            <Megaphone size={14} /> Tin ({notices.length})
          </button>
          {nativeInfo && (
            <button
              className="g-btn g-btn-sm"
              title="Đổi địa chỉ máy chủ"
              onClick={() => getNativeBridge()?.openServerSettings()}
            >
              <Server size={14} /> Server
            </button>
          )}
          <button
            className="g-btn g-btn-sm"
            title="Đăng xuất"
            onClick={() => { setPlayerToken(null); setPlayer(null); setMonsters([]); setBattleResult(null); }}
          >
            <LogOut size={14} />
          </button>
        </div>
      </div>

      {/* Starter Picker for brand-new accounts */}
      {monsters.length === 0 ? (
        <div className="g-card" style={{ textAlign: "center", padding: 28 }}>
          <h2 style={{ margin: "0 0 6px" }}>Chọn Quái Thú Khởi Đầu Miễn Phí</h2>
          <p style={{ color: "var(--g-muted)", margin: "0 0 22px" }}>
            Chọn 1 đồng đội đầu tiên (tặng kèm +500 Kim cương &amp; +3.000 Vàng khởi hành).
          </p>
          <div className="g-grid-3">
            {(catalog?.species.filter((s) => s.starter) ?? []).map((sp) => (
              <div key={sp.id} className="m-card rarity-SR" style={{ alignItems: "center", padding: 20 }}>
                <MonsterArt element={sp.element} color={sp.color} rarity={sp.rarity} size={88} />
                <div style={{ fontWeight: 700, fontSize: 16 }}>{sp.name}</div>
                <div style={{ fontSize: 12.5, color: "var(--g-muted)" }}>
                  {ELEMENT_LABELS[sp.element]?.icon} {ELEMENT_LABELS[sp.element]?.label} &middot; Skill: {sp.skill}
                </div>
                <div className="mono" style={{ fontSize: 12, color: "var(--g-muted)" }}>
                  HP {sp.hp} &middot; ATK {sp.atk} &middot; DEF {sp.def} &middot; SPD {sp.spd}
                </div>
                <button
                  className="g-btn g-btn-primary"
                  style={{ width: "100%", marginTop: 6 }}
                  disabled={busy}
                  onClick={() => void handlePickStarter(sp.id as "ignis_cub" | "aqua_fin" | "leaf_sprout")}
                >
                  Chọn {sp.name}
                </button>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <>
          {/* Main Game Tabs */}
          <div className="g-tabs">
            <button className={`g-tab${tab === "team" ? " active" : ""}`} onClick={() => setTab("team")}>
              <Users size={15} /> Quái Thú ({monsters.length})
            </button>
            <button className={`g-tab${tab === "battle" ? " active" : ""}`} onClick={() => setTab("battle")}>
              <Swords size={15} /> Đấu Trường (5 Ải)
            </button>
            <button className={`g-tab${tab === "summon" ? " active" : ""}`} onClick={() => setTab("summon")}>
              <Sparkles size={15} /> Triệu Hồi (Gacha)
            </button>
            <button className={`g-tab${tab === "events" ? " active" : ""}`} onClick={() => setTab("events")}>
              <CalendarClock size={15} /> Sự Kiện ({events.length})
            </button>
            <a href="/" className="g-tab" style={{ marginLeft: "auto", textDecoration: "none" }}>
              Web Admin &rarr;
            </a>
          </div>

          {/* TAB 1: MONSTER ROSTER */}
          {tab === "team" && (
            <div className="g-grid-3">
              {monsters.map((m) => {
                const lvCost = 500 * m.level;
                return (
                  <div key={m.id} className={`m-card rarity-${m.rarity}`}>
                    <div className="g-row" style={{ justifyContent: "space-between" }}>
                      <span className={`g-badge r-${m.rarity}`}>{m.rarity}</span>
                      <span className="mono" style={{ fontSize: 12, color: "var(--g-gold)" }}>
                        LC {m.power.toLocaleString("vi-VN")}
                      </span>
                    </div>
                    <div className="g-row" style={{ gap: 12 }}>
                      <MonsterArt element={m.element} color={m.color} rarity={m.rarity} size={64} />
                      <div>
                        <div style={{ fontWeight: 700, fontSize: 15 }}>{m.nickname}</div>
                        <div style={{ fontSize: 12, color: "var(--g-muted)" }}>
                          Lv.{m.level} &middot; {ELEMENT_LABELS[m.element]?.icon} {ELEMENT_LABELS[m.element]?.label}
                        </div>
                        <div style={{ fontSize: 11.5, color: "#93c5fd" }}>Skill: {m.skill}</div>
                      </div>
                    </div>
                    <div className="mono" style={{ fontSize: 11.5, color: "var(--g-muted)" }}>
                      HP {m.hp} &middot; ATK {m.atk} &middot; DEF {m.defense} &middot; SPD {m.speed}
                    </div>
                    <div className="g-row" style={{ marginTop: 4 }}>
                      <button
                        className={`g-btn g-btn-sm ${m.is_in_team ? "g-btn-green" : ""}`}
                        style={{ flex: 1 }}
                        onClick={() => void handleToggleTeam(m)}
                      >
                        {m.is_in_team ? "Đang ra trận" : "Cho ra trận"}
                      </button>
                      <button
                        className="g-btn g-btn-sm g-btn-gold"
                        style={{ flex: 1 }}
                        disabled={busy || player.gold < lvCost}
                        onClick={() => void handleLevelUp(m)}
                      >
                        <ArrowUpCircle size={13} /> Up ({lvCost.toLocaleString("vi-VN")}G)
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {/* TAB 2: ARENA BATTLE */}
          {tab === "battle" && (
            <div className="g-grid-2">
              <div className="g-card">
                <h3 style={{ margin: "0 0 12px" }}>Chọn Ải Khiêu Chiến (Đội hình: {teamMonsters.length}/3)</h3>
                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  {(catalog?.stages ?? []).map((st) => (
                    <div
                      key={st.stage}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        padding: 12,
                        borderRadius: 10,
                        background: "#0a1020",
                        border: "1px solid var(--g-border)",
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 700 }}>
                          Ải {st.stage}: {st.name}{" "}
                          <span className="g-badge r-UR mono">Boss Lv.{st.enemy_lv}</span>
                        </div>
                        <div className="mono" style={{ fontSize: 11.5, color: "var(--g-muted)", marginTop: 3 }}>
                          Thưởng: +{st.gold.toLocaleString("vi-VN")} Vàng &middot; +{st.diamonds} KC &middot; +{st.exp} EXP
                        </div>
                      </div>
                      <button className="g-btn g-btn-primary g-btn-sm" disabled={busy} onClick={() => void handleFight(st.stage)}>
                        <Swords size={13} /> Đánh
                      </button>
                    </div>
                  ))}
                </div>
              </div>

              <div className="g-card">
                <h3 style={{ margin: "0 0 10px" }}>Diễn biến Trận Đấu</h3>
                {!battleResult ? (
                  <div style={{ color: "var(--g-muted)" }}>Chọn 1 ải bên trái và bấm <strong>Đánh</strong> để khiêu chiến!</div>
                ) : (
                  <div>
                    <div
                      style={{
                        padding: 12,
                        borderRadius: 10,
                        marginBottom: 12,
                        background: battleResult.victory ? "rgba(52,211,153,0.14)" : "rgba(251,113,133,0.14)",
                        border: `1px solid ${battleResult.victory ? "#34d399" : "#fb7185"}`,
                      }}
                    >
                      <div style={{ fontWeight: 800, fontSize: 16 }}>
                        {battleResult.victory ? "CHIẾN THẮNG!" : "THẤT BẠI — HÃY NÂNG CẤP THÊM!"}
                      </div>
                      <div className="mono" style={{ fontSize: 12, marginTop: 4 }}>
                        Boss {battleResult.enemy_name} (Lv.{battleResult.enemy_level}) &middot; Nhận +{battleResult.reward_gold.toLocaleString("vi-VN")} Vàng, +{battleResult.reward_diamonds} KC, +{battleResult.reward_exp} EXP
                      </div>
                    </div>
                    <div style={{ maxHeight: 330, overflowY: "auto", display: "flex", flexDirection: "column", gap: 6 }}>
                      {battleResult.turns.map((t, i) => (
                        <div
                          key={i}
                          className="mono"
                          style={{
                            fontSize: 11.5,
                            padding: "6px 9px",
                            borderRadius: 7,
                            background: "#090f1d",
                            border: "1px solid var(--g-border)",
                          }}
                        >
                          <span style={{ color: "var(--g-muted)" }}>[Lượt {t.turn}]</span>{" "}
                          <strong>{t.attacker}</strong> dùng <span style={{ color: "#7dd3fc" }}>{t.skill}</span> &rarr;{" "}
                          <strong>{t.defender}</strong> mất{" "}
                          <strong style={{ color: t.effectiveness === "super" ? "#fbbf24" : "#fb7185" }}>
                            -{t.damage}
                          </strong>
                          {t.effectiveness === "super" ? " (Khắc hệ!)" : t.effectiveness === "resist" ? " (Kháng)" : ""}{" "}
                          <span style={{ color: "var(--g-muted)" }}>
                            (HP {t.defender_hp_left}/{t.defender_max_hp})
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* TAB 3: SUMMON / GACHA */}
          {tab === "summon" && (
            <div className="g-card" style={{ textAlign: "center", padding: 26 }}>
              <h2 style={{ margin: "0 0 6px" }}>Vòng Quay Triệu Hồi Quái Thú</h2>
              <p style={{ color: "var(--g-muted)", margin: "0 0 18px" }}>
                Tỷ lệ: <strong>UR 4%</strong> &middot; <strong>SSR 14%</strong> &middot; <strong>SR 37%</strong> &middot; R 45% (Quay 5x bảo hiểm SR+!)
              </p>
              <div className="g-row" style={{ justifyContent: "center", gap: 14, marginBottom: 20 }}>
                <button className="g-btn g-btn-primary" style={{ padding: "12px 22px" }} disabled={busy} onClick={() => void handleSummon(1)}>
                  <Sparkles size={15} /> Quay x1 ({catalog?.summon_cost_1 ?? 200} 💎)
                </button>
                <button className="g-btn g-btn-gold" style={{ padding: "12px 22px" }} disabled={busy} onClick={() => void handleSummon(5)}>
                  <Sparkles size={15} /> Quay x5 ({catalog?.summon_cost_5 ?? 900} 💎 · Bảo hiểm SR+)
                </button>
              </div>

              {summonResult && (
                <div className="g-grid-3" style={{ textAlign: "left" }}>
                  {summonResult.map((m) => (
                    <div key={m.id} className={`m-card rarity-${m.rarity}`} style={{ alignItems: "center" }}>
                      <span className={`g-badge r-${m.rarity}`}>{m.rarity}</span>
                      <MonsterArt element={m.element} color={m.color} rarity={m.rarity} size={74} />
                      <div style={{ fontWeight: 700 }}>{m.nickname}</div>
                      <div style={{ fontSize: 12, color: "var(--g-muted)" }}>
                        {ELEMENT_LABELS[m.element]?.icon} {m.skill}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* TAB 4: LIVE EVENTS */}
          {tab === "events" && (
            <div className="g-grid-2">
              {events.length === 0 ? (
                <div className="g-card" style={{ color: "var(--g-muted)" }}>
                  Hiện chưa có sự kiện đang hoạt động cho cụm <code>{player.server_code}</code>. Tạo sự kiện ở Web Admin (tab <strong>Giftcode &amp; Sự kiện</strong>) để thấy hiện ngay tại đây!
                </div>
              ) : (
                events.map((ev) => (
                  <div key={ev.id} className="g-card">
                    <div className="g-row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                      <span className="g-badge r-SR mono">{ev.event_type}</span>
                      <span className="g-badge r-R mono">{ev.server_scope}</span>
                    </div>
                    <h3 style={{ margin: "0 0 6px" }}>{ev.title}</h3>
                    <p style={{ color: "var(--g-muted)", margin: "0 0 10px" }}>{ev.description || "Sự kiện đặc biệt đang diễn ra!"}</p>
                    <pre className="mono" style={{ background: "#090f1d", padding: 10, borderRadius: 8, margin: 0, overflowX: "auto" }}>
                      {ev.config_json}
                    </pre>
                  </div>
                ))
              )}
            </div>
          )}
        </>
      )}

      {/* Modal: Announcements */}
      {showNotices && (
        <div className="g-modal-bg" onClick={() => setShowNotices(false)}>
          <div className="g-modal" onClick={(e) => e.stopPropagation()}>
            <div className="g-row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>Thông Báo Hệ Thống ({player.server_code})</h3>
              <button className="g-btn g-btn-sm" onClick={() => setShowNotices(false)}>Đóng</button>
            </div>
            {notices.length === 0 ? (
              <div style={{ color: "var(--g-muted)" }}>Chưa có thông báo nào. Tạo ở Web Admin &rarr; Server &amp; Thông báo!</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {notices.map((n) => (
                  <div key={n.id} style={{ background: "#090f1d", padding: 12, borderRadius: 10, border: "1px solid var(--g-border)" }}>
                    <div style={{ fontWeight: 700, marginBottom: 4 }}>{n.title}</div>
                    <div style={{ fontSize: 13, color: "var(--g-muted)", whiteSpace: "pre-wrap" }}>{n.content}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Modal: Giftcode */}
      {showGift && (
        <div className="g-modal-bg" onClick={() => setShowGift(false)}>
          <div className="g-modal" onClick={(e) => e.stopPropagation()}>
            <h3 style={{ margin: "0 0 10px" }}>Nhập Mã Quà Tặng (Giftcode)</h3>
            <form onSubmit={handleRedeemGift} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <input
                className="g-input mono"
                value={giftCode}
                onChange={(e) => setGiftCode(e.target.value)}
                placeholder="Nhập mã tạo từ Web Admin (vd: OPENSERVER2026)"
                required
              />
              <div className="g-row" style={{ justifyContent: "flex-end" }}>
                <button type="button" className="g-btn" onClick={() => setShowGift(false)}>Hủy</button>
                <button type="submit" className="g-btn g-btn-gold" disabled={busy}>Đổi Quà Ngay</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Mailbox */}
      {showMail && (
        <div className="g-modal-bg" onClick={() => setShowMail(false)}>
          <div className="g-modal" onClick={(e) => e.stopPropagation()}>
            <div className="g-row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>Hộp Thư ({mails.length})</h3>
              <button className="g-btn g-btn-sm" onClick={() => setShowMail(false)}>Đóng</button>
            </div>
            {mails.length === 0 ? (
              <div style={{ color: "var(--g-muted)" }}>Hộp thư trống. Hãy nhập Giftcode hoặc gửi quà từ Web Admin!</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {mails.map((m) => (
                  <div key={m.id} style={{ background: "#090f1d", padding: 12, borderRadius: 10, border: "1px solid var(--g-border)" }}>
                    <div className="g-row" style={{ justifyContent: "space-between", marginBottom: 4 }}>
                      <strong>{m.title}</strong>
                      {m.is_claimed ? (
                        <span className="g-badge r-R"><CheckCircle2 size={11} /> Đã nhận</span>
                      ) : (
                        <button className="g-btn g-btn-sm g-btn-gold" disabled={busy} onClick={() => void handleClaimMail(m.id)}>
                          Nhận Quà
                        </button>
                      )}
                    </div>
                    <div style={{ fontSize: 12.5, color: "var(--g-muted)", marginBottom: 6 }}>{m.content}</div>
                    <div className="mono" style={{ fontSize: 11.5, color: "#fde047" }}>
                      Quà: {m.attachments_json}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {toast && <div className="g-toast">{toast}</div>}
    </div>
  );
}
