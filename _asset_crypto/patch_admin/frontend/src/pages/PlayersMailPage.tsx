import { useEffect, useState, type FormEvent } from "react";
import { Ban, CheckCircle2, Mail, Search, Send, UserPlus, Users } from "lucide-react";
import { api, formatTime } from "../api";
import type { GameServerOut, PlayerMailOut, PlayerOut, UserOut } from "../types";

interface Props {
  user: UserOut;
  notify: (msg: string, ok?: boolean) => void;
}

export function PlayersMailPage({ user, notify }: Props) {
  const [players, setPlayers] = useState<PlayerOut[]>([]);
  const [servers, setServers] = useState<GameServerOut[]>([]);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [busy, setBusy] = useState(false);

  // Create player modal
  const [showCreate, setShowCreate] = useState(false);
  const [newUser, setNewUser] = useState("");
  const [newPw, setNewPw] = useState("");
  const [newNick, setNewNick] = useState("");
  const [newSrv, setNewSrv] = useState("S1");

  // Ban modal
  const [banTarget, setBanTarget] = useState<PlayerOut | null>(null);
  const [banReason, setBanReason] = useState("Sử dụng phần mềm gian lận");
  const [banHours, setBanHours] = useState("");

  // Inspect player mailbox modal
  const [mailPlayer, setMailPlayer] = useState<PlayerOut | null>(null);
  const [playerMails, setPlayerMails] = useState<PlayerMailOut[]>([]);

  // Send GM Mail form
  const [mailMode, setMailMode] = useState<"single" | "server" | "all">("single");
  const [mailUid, setMailUid] = useState("");
  const [mailSrv, setMailSrv] = useState("S1");
  const [mailTitle, setMailTitle] = useState("Quà Đền Bù Bảo Trì");
  const [mailContent, setMailContent] = useState("Cảm ơn bạn đã đồng hành cùng PokeMew!");
  const [mailAtt, setMailAtt] = useState('[{"item_id":"diamond","qty":500},{"item_id":"gold","qty":20000}]');

  const canOperate = user.role === "admin" || user.role === "operator";

  async function load(search = q, st = statusFilter) {
    try {
      const [plRes, srvs] = await Promise.all([
        api.listPlayers({ q: search, status: st, page: 1, page_size: 40 }),
        api.listServers(),
      ]);
      setPlayers(plRes.items);
      setTotal(plRes.total);
      setServers(srvs);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Lỗi tải danh sách người chơi", false);
    }
  }

  useEffect(() => {
    void load("", "");
  }, []);

  async function handleCreatePlayer(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const created = await api.createPlayer({
        username: newUser.trim(),
        password: newPw,
        nickname: newNick.trim() || undefined,
        server_code: newSrv,
      });
      notify(`Đã tạo tài khoản ${created.username} (${created.uid})`);
      setShowCreate(false);
      setNewUser("");
      setNewPw("");
      setNewNick("");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Tạo người chơi thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleBanSubmit(e: FormEvent) {
    e.preventDefault();
    if (!banTarget) return;
    setBusy(true);
    try {
      const hrs = banHours.trim() ? Number(banHours) : null;
      await api.banPlayer(banTarget.id, banReason.trim(), hrs);
      notify(`Đã khóa tài khoản ${banTarget.username} (${banTarget.uid})`);
      setBanTarget(null);
      setBanHours("");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Ban thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleUnban(p: PlayerOut) {
    try {
      await api.unbanPlayer(p.id);
      notify(`Đã mở khóa ${p.username}`);
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Unban thất bại", false);
    }
  }

  async function openMailbox(p: PlayerOut) {
    setMailPlayer(p);
    try {
      setPlayerMails(await api.listPlayerMails(p.id));
    } catch (err) {
      notify(err instanceof Error ? err.message : "Không tải được hộp thư", false);
    }
  }

  async function handleSendMail(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await api.sendMail({
        target_mode: mailMode,
        player_uid: mailMode === "single" ? mailUid.trim() : null,
        server_code: mailMode === "server" ? mailSrv : null,
        title: mailTitle.trim(),
        content: mailContent.trim(),
        attachments_json: mailAtt,
      });
      notify(`Đã gửi thư "${res.title}" tới ${res.delivered_count} người chơi`);
      if (mailPlayer) {
        setPlayerMails(await api.listPlayerMails(mailPlayer.id));
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "Gửi thư thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y">
      <div className="page-header">
        <div>
          <h2>Người chơi (Accounts) &amp; Phát quà Hộp thư (GM Mail)</h2>
          <p>Quản lý tài khoản game, khóa/mở khóa (ban/unban), và gửi thư đính kèm vật phẩm tới 1 người hoặc toàn server.</p>
        </div>
        {canOperate && (
          <button className="btn btn-primary" onClick={() => setShowCreate(true)}>
            <UserPlus size={14} /> Tạo tài khoản test
          </button>
        )}
      </div>

      {/* Send GM Mail card */}
      <div className="card">
        <div className="card-title">
          <span className="row"><Send size={15} /> Gửi thư / Phát quà GM</span>
        </div>
        {!canOperate ? (
          <div className="alert alert-info">Tài khoản viewer chỉ có quyền xem.</div>
        ) : (
          <form onSubmit={handleSendMail}>
            <div className="row" style={{ marginBottom: 10 }}>
              <select
                className="select"
                style={{ width: 185 }}
                value={mailMode}
                onChange={(e) => setMailMode(e.target.value as "single" | "server" | "all")}
              >
                <option value="single">1 người chơi (UID/User)</option>
                <option value="server">Theo cụm Server</option>
                <option value="all">Toàn bộ người chơi (All)</option>
              </select>
              {mailMode === "single" && (
                <input
                  className="input mono"
                  style={{ maxWidth: 220 }}
                  placeholder="UID (PM100001) hoặc username"
                  value={mailUid}
                  onChange={(e) => setMailUid(e.target.value)}
                  required
                />
              )}
              {mailMode === "server" && (
                <select className="select mono" style={{ maxWidth: 220 }} value={mailSrv} onChange={(e) => setMailSrv(e.target.value)}>
                  {servers.map((s) => (
                    <option key={s.id} value={s.server_code}>{s.server_code} - {s.name}</option>
                  ))}
                  {servers.length === 0 && <option value="S1">S1</option>}
                </select>
              )}
              <input
                className="input"
                style={{ flex: 1, minWidth: 220 }}
                placeholder="Tiêu đề thư"
                value={mailTitle}
                onChange={(e) => setMailTitle(e.target.value)}
                required
              />
            </div>

            <div className="grid-2">
              <div className="field" style={{ marginBottom: 8 }}>
                <label>Nội dung thư</label>
                <textarea className="textarea" value={mailContent} onChange={(e) => setMailContent(e.target.value)} required />
              </div>
              <div className="field" style={{ marginBottom: 8 }}>
                <label>Vật phẩm đính kèm (JSON)</label>
                <textarea className="textarea mono" value={mailAtt} onChange={(e) => setMailAtt(e.target.value)} required />
              </div>
            </div>

            <button className="btn btn-primary" disabled={busy}>
              <Send size={14} /> {busy ? "Đang gửi..." : "Phát thư & quà"}
            </button>
          </form>
        )}
      </div>

      {/* Players table */}
      <div className="card">
        <div className="card-title">
          <span className="row"><Users size={15} /> Danh sách người chơi ({total})</span>
          <form className="row" onSubmit={(e) => { e.preventDefault(); void load(q, statusFilter); }}>
            <input
              className="input mono"
              style={{ width: 210 }}
              placeholder="Tìm UID / username / nickname..."
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
            <select className="select" style={{ width: 120 }} value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); void load(q, e.target.value); }}>
              <option value="">Mọi trạng thái</option>
              <option value="active">active</option>
              <option value="banned">banned</option>
            </select>
            <button className="btn btn-sm" type="submit"><Search size={13} /> Lọc</button>
          </form>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>UID / Username</th>
                <th>Server</th>
                <th>LV / VIP</th>
                <th>Kim cương / Vàng</th>
                <th>Trạng thái</th>
                <th>Đăng nhập cuối</th>
                <th>Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {players.length === 0 ? (
                <tr><td colSpan={7} style={{ color: "var(--text-muted)" }}>Chưa có người chơi nào. Dùng nút Tạo tài khoản test hoặc API <code>POST /api/game/auth/register</code>.</td></tr>
              ) : (
                players.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div className="mono" style={{ fontWeight: 700 }}>{p.uid}</div>
                      <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                        <code>{p.username}</code> · {p.nickname}
                      </div>
                    </td>
                    <td><span className="badge badge-info mono">{p.server_code}</span></td>
                    <td className="mono">Lv.{p.level} / VIP {p.vip_level}</td>
                    <td className="mono">
                      {p.diamonds.toLocaleString("vi-VN")} KC · {p.gold.toLocaleString("vi-VN")} G
                    </td>
                    <td>
                      {p.status === "active" ? (
                        <span className="badge badge-success">Active</span>
                      ) : (
                        <div>
                          <span className="badge badge-danger">Banned</span>
                          <div style={{ fontSize: 11, color: "var(--danger)", marginTop: 2 }}>{p.ban_reason}</div>
                        </div>
                      )}
                    </td>
                    <td className="mono" style={{ fontSize: 11.5 }}>{formatTime(p.last_login_at)}</td>
                    <td>
                      <div className="row" style={{ gap: 4 }}>
                        <button className="btn btn-sm" title="Xem hộp thư" onClick={() => void openMailbox(p)}>
                          <Mail size={12} /> Thư
                        </button>
                        {canOperate && (
                          <button
                            className="btn btn-sm"
                            title="Điền UID vào form gửi quà"
                            onClick={() => { setMailMode("single"); setMailUid(p.uid); }}
                          >
                            <Send size={12} />
                          </button>
                        )}
                        {canOperate && p.status === "active" && (
                          <button className="btn btn-sm btn-danger" onClick={() => setBanTarget(p)}>
                            <Ban size={12} /> Ban
                          </button>
                        )}
                        {canOperate && p.status === "banned" && (
                          <button className="btn btn-sm btn-success" onClick={() => void handleUnban(p)}>
                            <CheckCircle2 size={12} /> Unban
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Create Player Modal */}
      {showCreate && (
        <div className="modal-backdrop" onClick={() => setShowCreate(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>Tạo tài khoản người chơi</h3>
            <form onSubmit={handleCreatePlayer}>
              <div className="field">
                <label>Username</label>
                <input className="input mono" value={newUser} onChange={(e) => setNewUser(e.target.value)} required />
              </div>
              <div className="field">
                <label>Mật khẩu (&ge; 6 ký tự)</label>
                <input className="input" type="password" minLength={6} value={newPw} onChange={(e) => setNewPw(e.target.value)} required />
              </div>
              <div className="row">
                <div className="field" style={{ flex: 2 }}>
                  <label>Nickname</label>
                  <input className="input" value={newNick} onChange={(e) => setNewNick(e.target.value)} placeholder="Tên nhân vật" />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>Server</label>
                  <select className="select mono" value={newSrv} onChange={(e) => setNewSrv(e.target.value)}>
                    {servers.map((s) => <option key={s.id} value={s.server_code}>{s.server_code}</option>)}
                    {servers.length === 0 && <option value="S1">S1</option>}
                  </select>
                </div>
              </div>
              <div className="row" style={{ justifyContent: "flex-end" }}>
                <button type="button" className="btn" onClick={() => setShowCreate(false)}>Hủy</button>
                <button type="submit" className="btn btn-primary" disabled={busy}>Tạo tài khoản</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Ban Modal */}
      {banTarget && (
        <div className="modal-backdrop" onClick={() => setBanTarget(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>Khóa tài khoản <code>{banTarget.username}</code> ({banTarget.uid})</h3>
            <form onSubmit={handleBanSubmit}>
              <div className="field">
                <label>Lý do khóa</label>
                <input className="input" value={banReason} onChange={(e) => setBanReason(e.target.value)} required />
              </div>
              <div className="field">
                <label>Thời hạn (giờ — để trống = khóa vĩnh viễn)</label>
                <input className="input mono" type="number" min={1} value={banHours} onChange={(e) => setBanHours(e.target.value)} placeholder="vd: 24 hoặc để trống" />
              </div>
              <div className="row" style={{ justifyContent: "flex-end" }}>
                <button type="button" className="btn" onClick={() => setBanTarget(null)}>Hủy</button>
                <button type="submit" className="btn btn-danger" disabled={busy}>Xác nhận Ban</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Mailbox Modal */}
      {mailPlayer && (
        <div className="modal-backdrop" onClick={() => setMailPlayer(null)}>
          <div className="modal modal-lg" onClick={(e) => e.stopPropagation()}>
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>
                Hộp thư của <code>{mailPlayer.username}</code> ({mailPlayer.uid})
              </h3>
              <button className="btn btn-sm" onClick={() => setMailPlayer(null)}>Đóng</button>
            </div>
            <div className="table-wrap" style={{ maxHeight: 420 }}>
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Tiêu đề &amp; Nội dung</th>
                    <th>Quà đính kèm</th>
                    <th>Trạng thái</th>
                    <th>Thời gian</th>
                  </tr>
                </thead>
                <tbody>
                  {playerMails.length === 0 ? (
                    <tr><td colSpan={5} style={{ color: "var(--text-muted)" }}>Hộp thư trống.</td></tr>
                  ) : (
                    playerMails.map((m) => (
                      <tr key={m.id}>
                        <td className="mono">#{m.id}</td>
                        <td>
                          <div style={{ fontWeight: 600 }}>{m.title}</div>
                          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{m.content}</div>
                        </td>
                        <td className="mono" style={{ fontSize: 11.5 }}>{m.attachments_json}</td>
                        <td>
                          <span className={m.is_claimed ? "badge badge-success" : "badge badge-warning"}>
                            {m.is_claimed ? "Đã nhận" : "Chưa nhận"}
                          </span>
                        </td>
                        <td className="mono" style={{ fontSize: 11.5 }}>{formatTime(m.created_at)}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
