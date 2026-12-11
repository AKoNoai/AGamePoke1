import { useEffect, useState, type FormEvent } from "react";
import { ExternalLink, Megaphone, Pin, Plus, Server, Trash2 } from "lucide-react";
import { api, formatTime } from "../api";
import type { AnnouncementOut, GameServerOut, UserOut } from "../types";

interface Props {
  user: UserOut;
  notify: (msg: string, ok?: boolean) => void;
}

export function ServersNoticesPage({ user, notify }: Props) {
  const [servers, setServers] = useState<GameServerOut[]>([]);
  const [notices, setNotices] = useState<AnnouncementOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  // New server modal
  const [showSrvModal, setShowSrvModal] = useState(false);
  const [srvCode, setSrvCode] = useState("");
  const [srvName, setSrvName] = useState("");
  const [srvHost, setSrvHost] = useState("127.0.0.1");
  const [srvPort, setSrvPort] = useState("9003");
  const [srvChannel, setSrvChannel] = useState("prod");
  const [srvBadge, setSrvBadge] = useState<GameServerOut["badge"]>("new");
  const [srvStatus, setSrvStatus] = useState<GameServerOut["status"]>("online");
  const [srvMaintMsg, setSrvMaintMsg] = useState("");

  // New announcement form
  const [annTitle, setAnnTitle] = useState("");
  const [annContent, setAnnContent] = useState("");
  const [annCat, setAnnCat] = useState<AnnouncementOut["category"]>("notice");
  const [annScope, setAnnScope] = useState("all");
  const [annPinned, setAnnPinned] = useState(false);
  const [annPriority, setAnnPriority] = useState("10");

  const canOperate = user.role === "admin" || user.role === "operator";
  const isAdmin = user.role === "admin";

  async function load() {
    setLoading(true);
    try {
      const [srvs, anns] = await Promise.all([api.listServers(), api.listAnnouncements()]);
      setServers(srvs);
      setNotices(anns);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Lỗi tải Server / Thông báo", false);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function handleCreateServer(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const created = await api.createServer({
        server_code: srvCode.trim(),
        name: srvName.trim(),
        host: srvHost.trim(),
        port: Number(srvPort) || 9000,
        channel: srvChannel,
        status: srvStatus,
        badge: srvBadge,
        sort_order: servers.length * 10 + 10,
        maintenance_message: srvMaintMsg.trim(),
      });
      notify(`Đã tạo máy chủ ${created.server_code} (${created.name})`);
      setShowSrvModal(false);
      setSrvCode("");
      setSrvName("");
      setSrvMaintMsg("");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Tạo máy chủ thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleChangeServerStatus(s: GameServerOut, status: GameServerOut["status"]) {
    setBusy(true);
    try {
      await api.updateServer(s.id, { status });
      notify(`Server ${s.server_code} → ${status}`);
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Cập nhật thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleChangeServerBadge(s: GameServerOut, badge: GameServerOut["badge"]) {
    try {
      await api.updateServer(s.id, { badge });
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Cập nhật badge thất bại", false);
    }
  }

  async function handleDeleteServer(s: GameServerOut) {
    if (!confirm(`Xóa máy chủ ${s.server_code} (${s.name})?`)) return;
    try {
      await api.deleteServer(s.id);
      notify(`Đã xóa server ${s.server_code}`);
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Xóa thất bại", false);
    }
  }

  async function handleCreateNotice(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.createAnnouncement({
        title: annTitle.trim(),
        content: annContent.trim(),
        category: annCat,
        server_scope: annScope.trim() || "all",
        priority: Number(annPriority) || 0,
        is_pinned: annPinned,
        is_active: true,
      });
      notify("Đã đăng thông báo in-game");
      setAnnTitle("");
      setAnnContent("");
      setAnnPinned(false);
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Đăng thông báo thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function toggleNotice(a: AnnouncementOut, patch: Partial<AnnouncementOut>) {
    try {
      await api.updateAnnouncement(a.id, patch);
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Cập nhật thất bại", false);
    }
  }

  async function deleteNotice(a: AnnouncementOut) {
    if (!confirm(`Xóa thông báo "${a.title}"?`)) return;
    try {
      await api.deleteAnnouncement(a.id);
      notify("Đã xóa thông báo");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Xóa thất bại", false);
    }
  }

  function statusBadge(st: GameServerOut["status"]) {
    if (st === "online") return "badge badge-success";
    if (st === "maintenance") return "badge badge-warning";
    if (st === "full") return "badge badge-danger";
    return "badge badge-muted";
  }

  return (
    <div className="space-y">
      <div className="page-header">
        <div>
          <h2>Máy chủ (Servers) &amp; Thông báo in-game</h2>
          <p>Quản lý danh sách server cho màn hình chọn cụm và thông báo bảo trì / sự kiện hiển thị khi vào game.</p>
        </div>
        <div className="row">
          <a className="btn btn-sm" href="/api/game/servers?channel=prod" target="_blank" rel="noreferrer">
            <ExternalLink size={12} /> /api/game/servers
          </a>
          <a className="btn btn-sm" href="/api/game/announcements" target="_blank" rel="noreferrer">
            <ExternalLink size={12} /> /api/game/announcements
          </a>
          {canOperate && (
            <button className="btn btn-primary" onClick={() => setShowSrvModal(true)}>
              <Plus size={14} /> Thêm Server
            </button>
          )}
        </div>
      </div>

      {/* Servers table */}
      <div className="card">
        <div className="card-title">
          <span className="row"><Server size={15} /> Danh sách Máy chủ ({servers.length})</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Mã</th>
                <th>Tên máy chủ</th>
                <th>Host : Port</th>
                <th>Kênh</th>
                <th>Badge</th>
                <th>Trạng thái</th>
                <th>Online</th>
                <th>Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={8}>Đang tải...</td></tr>
              ) : servers.length === 0 ? (
                <tr><td colSpan={8} style={{ color: "var(--text-muted)" }}>Chưa có máy chủ nào.</td></tr>
              ) : (
                servers.map((s) => (
                  <tr key={s.id}>
                    <td className="mono" style={{ fontWeight: 700 }}>{s.server_code}</td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{s.name}</div>
                      {s.maintenance_message && (
                        <div style={{ fontSize: 11.5, color: "var(--warning)" }}>{s.maintenance_message}</div>
                      )}
                    </td>
                    <td className="mono">{s.host}:{s.port}</td>
                    <td><span className="badge badge-info">{s.channel}</span></td>
                    <td>
                      {canOperate ? (
                        <select
                          className="select"
                          style={{ width: 112, padding: "4px 6px", fontSize: 12 }}
                          value={s.badge}
                          onChange={(e) => void handleChangeServerBadge(s, e.target.value as GameServerOut["badge"])}
                        >
                          <option value="none">none</option>
                          <option value="new">new</option>
                          <option value="hot">hot</option>
                          <option value="recommend">recommend</option>
                        </select>
                      ) : (
                        <span className="badge badge-purple">{s.badge}</span>
                      )}
                    </td>
                    <td>
                      {canOperate ? (
                        <select
                          className="select"
                          style={{ width: 128, padding: "4px 6px", fontSize: 12 }}
                          value={s.status}
                          disabled={busy}
                          onChange={(e) => void handleChangeServerStatus(s, e.target.value as GameServerOut["status"])}
                        >
                          <option value="online">online</option>
                          <option value="maintenance">maintenance</option>
                          <option value="full">full</option>
                          <option value="hidden">hidden</option>
                        </select>
                      ) : (
                        <span className={statusBadge(s.status)}>{s.status}</span>
                      )}
                    </td>
                    <td className="mono">{s.online_count} / {s.max_players}</td>
                    <td>
                      {isAdmin && (
                        <button className="btn btn-sm btn-danger" onClick={() => void handleDeleteServer(s)}>
                          <Trash2 size={12} />
                        </button>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Announcements */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span className="row"><Megaphone size={15} /> Đăng thông báo mới</span>
          </div>
          {!canOperate ? (
            <div className="alert alert-info">Tài khoản viewer chỉ có quyền xem.</div>
          ) : (
            <form onSubmit={handleCreateNotice}>
              <div className="field">
                <label>Tiêu đề thông báo</label>
                <input
                  className="input"
                  value={annTitle}
                  onChange={(e) => setAnnTitle(e.target.value)}
                  placeholder="vd: ★ THÔNG BÁO: MÁY CHỦ MỚI S2 - PHƯỢNG HOÀNG ★"
                  required
                />
              </div>
              <div className="field">
                <label>Nội dung chi tiết</label>
                <textarea
                  className="textarea"
                  style={{ minHeight: 110 }}
                  value={annContent}
                  onChange={(e) => setAnnContent(e.target.value)}
                  placeholder="Nhập nội dung thông báo hiển thị khi người chơi mở game..."
                  required
                />
              </div>
              <div className="row" style={{ marginBottom: 12 }}>
                <select className="select" style={{ flex: 1 }} value={annCat} onChange={(e) => setAnnCat(e.target.value as AnnouncementOut["category"])}>
                  <option value="notice">Loại: Thông báo (notice)</option>
                  <option value="event">Loại: Sự kiện (event)</option>
                  <option value="maintenance">Loại: Bảo trì (maintenance)</option>
                  <option value="urgent">Loại: Khẩn cấp (urgent)</option>
                </select>
                <input className="input mono" style={{ width: 120 }} value={annScope} onChange={(e) => setAnnScope(e.target.value)} placeholder="all / S1,S2" />
                <input className="input mono" style={{ width: 80 }} type="number" value={annPriority} onChange={(e) => setAnnPriority(e.target.value)} title="Độ ưu tiên" />
              </div>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <label className="row" style={{ fontSize: 12.5, color: "var(--text-muted)", cursor: "pointer" }}>
                  <input type="checkbox" checked={annPinned} onChange={(e) => setAnnPinned(e.target.checked)} />
                  Ghim lên đầu (Pinned)
                </label>
                <button className="btn btn-primary" disabled={busy}>
                  <Megaphone size={14} /> Đăng thông báo
                </button>
              </div>
            </form>
          )}
        </div>

        <div className="card">
          <div className="card-title"><span>Danh sách thông báo ({notices.length})</span></div>
          <div className="space-y" style={{ gap: 10, maxHeight: 420, overflowY: "auto" }}>
            {notices.length === 0 ? (
              <div style={{ color: "var(--text-muted)" }}>Chưa có thông báo nào.</div>
            ) : (
              notices.map((a) => (
                <div
                  key={a.id}
                  style={{
                    background: "var(--surface-2)",
                    border: "1px solid var(--border)",
                    borderRadius: 9,
                    padding: 12,
                    opacity: a.is_active ? 1 : 0.55,
                  }}
                >
                  <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                    <div className="row">
                      {a.is_pinned && <span className="badge badge-warning"><Pin size={10} /> Pin</span>}
                      <span className={a.category === "urgent" || a.category === "maintenance" ? "badge badge-danger" : "badge badge-info"}>
                        {a.category}
                      </span>
                      <span className="badge badge-muted mono">{a.server_scope}</span>
                    </div>
                    {canOperate && (
                      <div className="row" style={{ gap: 4 }}>
                        <button
                          className="btn btn-sm"
                          onClick={() => void toggleNotice(a, { is_pinned: !a.is_pinned })}
                          title="Ghim / Bỏ ghim"
                        >
                          <Pin size={12} />
                        </button>
                        <button
                          className={`btn btn-sm ${a.is_active ? "btn-warning" : "btn-success"}`}
                          onClick={() => void toggleNotice(a, { is_active: !a.is_active })}
                        >
                          {a.is_active ? "Ẩn" : "Bật"}
                        </button>
                        <button className="btn btn-sm btn-danger" onClick={() => void deleteNotice(a)}>
                          <Trash2 size={12} />
                        </button>
                      </div>
                    )}
                  </div>
                  <div style={{ fontWeight: 600, marginBottom: 4 }}>{a.title}</div>
                  <div style={{ fontSize: 12.5, color: "var(--text-muted)", whiteSpace: "pre-wrap" }}>{a.content}</div>
                  <div style={{ fontSize: 11, color: "var(--text-dim)", marginTop: 6 }}>
                    {formatTime(a.created_at)} · bởi <code>{a.created_by}</code>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Add Server Modal */}
      {showSrvModal && (
        <div className="modal-backdrop" onClick={() => setShowSrvModal(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>Thêm máy chủ mới</h3>
            <form onSubmit={handleCreateServer}>
              <div className="row">
                <div className="field" style={{ flex: 1 }}>
                  <label>Mã server (vd: S3)</label>
                  <input className="input mono" value={srvCode} onChange={(e) => setSrvCode(e.target.value)} required />
                </div>
                <div className="field" style={{ flex: 2 }}>
                  <label>Tên hiển thị</label>
                  <input className="input" value={srvName} onChange={(e) => setSrvName(e.target.value)} placeholder="S3 - Huyền Thoại" required />
                </div>
              </div>
              <div className="row">
                <div className="field" style={{ flex: 2 }}>
                  <label>Host / IP</label>
                  <input className="input mono" value={srvHost} onChange={(e) => setSrvHost(e.target.value)} required />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>Port</label>
                  <input className="input mono" type="number" value={srvPort} onChange={(e) => setSrvPort(e.target.value)} required />
                </div>
              </div>
              <div className="row">
                <div className="field" style={{ flex: 1 }}>
                  <label>Kênh</label>
                  <select className="select" value={srvChannel} onChange={(e) => setSrvChannel(e.target.value)}>
                    <option value="prod">prod</option>
                    <option value="staging">staging</option>
                  </select>
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>Trạng thái</label>
                  <select className="select" value={srvStatus} onChange={(e) => setSrvStatus(e.target.value as GameServerOut["status"])}>
                    <option value="online">online</option>
                    <option value="maintenance">maintenance</option>
                    <option value="full">full</option>
                    <option value="hidden">hidden</option>
                  </select>
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>Badge</label>
                  <select className="select" value={srvBadge} onChange={(e) => setSrvBadge(e.target.value as GameServerOut["badge"])}>
                    <option value="new">new</option>
                    <option value="hot">hot</option>
                    <option value="recommend">recommend</option>
                    <option value="none">none</option>
                  </select>
                </div>
              </div>
              <div className="field">
                <label>Thông báo bảo trì (tùy chọn)</label>
                <input className="input" value={srvMaintMsg} onChange={(e) => setSrvMaintMsg(e.target.value)} placeholder="Bảo trì định kỳ đến 10:00..." />
              </div>
              <div className="row" style={{ justifyContent: "flex-end" }}>
                <button type="button" className="btn" onClick={() => setShowSrvModal(false)}>Hủy</button>
                <button type="submit" className="btn btn-primary" disabled={busy}>Tạo Server</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
