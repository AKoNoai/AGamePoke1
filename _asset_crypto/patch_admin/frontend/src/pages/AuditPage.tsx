import { useEffect, useState, type FormEvent } from "react";
import { Copy, Key, ScrollText, Search, UserPlus } from "lucide-react";
import { api, formatTime } from "../api";
import type { AuditLogOut, UserOut } from "../types";

interface Props {
  user: UserOut;
  notify: (msg: string, ok?: boolean) => void;
}

export function AuditPage({ user, notify }: Props) {
  const [logs, setLogs] = useState<AuditLogOut[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [actionFilter, setActionFilter] = useState("");
  const [actorFilter, setActorFilter] = useState("");

  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");

  const [users, setUsers] = useState<UserOut[]>([]);
  const [newUser, setNewUser] = useState("");
  const [newUserPw, setNewUserPw] = useState("");
  const [newUserRole, setNewUserRole] = useState<"admin" | "operator" | "viewer">("operator");

  const isAdmin = user.role === "admin";
  const origin = window.location.origin;

  async function loadLogs(pg = page) {
    try {
      const res = await api.auditLogs({
        action: actionFilter,
        actor: actorFilter,
        page: pg,
        page_size: 30,
      });
      setLogs(res.items);
      setTotal(res.total);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Lỗi tải audit log", false);
    }
  }

  useEffect(() => {
    void loadLogs(1);
    if (isAdmin) {
      api.listUsers().then(setUsers).catch(() => {});
    }
  }, []);

  async function handleChangePw(e: FormEvent) {
    e.preventDefault();
    try {
      await api.changePassword(curPw, newPw);
      notify("Đã đổi mật khẩu thành công");
      setCurPw("");
      setNewPw("");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Đổi mật khẩu thất bại", false);
    }
  }

  async function handleCreateUser(e: FormEvent) {
    e.preventDefault();
    try {
      await api.createUser(newUser.trim(), newUserPw, newUserRole);
      notify(`Đã tạo tài khoản ${newUser.trim()} (${newUserRole})`);
      setNewUser("");
      setNewUserPw("");
      setUsers(await api.listUsers());
    } catch (err) {
      notify(err instanceof Error ? err.message : "Tạo tài khoản thất bại", false);
    }
  }

  function copy(text: string) {
    navigator.clipboard.writeText(text).then(() => notify(`Đã copy: ${text}`));
  }

  const cdnDocs = [
    ["Kênh prod mới nhất", `${origin}/cdn/channels/prod/latest.json`],
    ["Manifest JSON", `${origin}/cdn/releases/<version>/manifest.json`],
    ["patch_seed.tsv (encrypted MD5)", `${origin}/cdn/releases/<version>/patch_seed.tsv?mode=encrypted`],
    ["patch_seed.tsv bọc PMAC v1", `${origin}/cdn/releases/<version>/patch_seed.tsv?wrap_pmac=true`],
    ["Delta diff JSON", `${origin}/cdn/releases/<to>/diff/<from>.json`],
    ["Tải file (hỗ trợ HTTP Range)", `${origin}/cdn/releases/<version>/files/<rel_path>`],
  ];

  const totalPages = Math.max(1, Math.ceil(total / 30));

  return (
    <div className="space-y">
      <div className="page-header">
        <div>
          <h2>Nhật ký, Endpoint CDN &amp; Tài khoản</h2>
          <p>Theo dõi mọi thao tác quản trị, danh sách URL CDN cho client và phân quyền RBAC.</p>
        </div>
      </div>

      {/* CDN Endpoint cheat-sheet */}
      <div className="card">
        <div className="card-title"><span>Public CDN Endpoints</span></div>
        <div className="space-y" style={{ gap: 6 }}>
          {cdnDocs.map(([label, url]) => (
            <div key={label} className="row" style={{ justifyContent: "space-between", padding: "6px 10px", background: "#0c1220", borderRadius: 7, border: "1px solid var(--border)" }}>
              <span style={{ fontSize: 12.5, color: "var(--text-muted)", minWidth: 210 }}>{label}</span>
              <code style={{ flex: 1, color: "var(--primary)", overflowX: "auto" }}>{url}</code>
              <button className="btn btn-sm" onClick={() => copy(url)}><Copy size={12} /></button>
            </div>
          ))}
        </div>
      </div>

      {/* Password & Users */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title"><span className="row"><Key size={15} /> Đổi mật khẩu ({user.username})</span></div>
          <form onSubmit={handleChangePw}>
            <div className="field">
              <label>Mật khẩu hiện tại</label>
              <input className="input" type="password" value={curPw} onChange={(e) => setCurPw(e.target.value)} required />
            </div>
            <div className="field">
              <label>Mật khẩu mới (tối thiểu 8 ký tự)</label>
              <input className="input" type="password" minLength={8} value={newPw} onChange={(e) => setNewPw(e.target.value)} required />
            </div>
            <button className="btn btn-primary">Cập nhật mật khẩu</button>
          </form>
        </div>

        {isAdmin && (
          <div className="card">
            <div className="card-title"><span className="row"><UserPlus size={15} /> Quản lý tài khoản Admin/GM</span></div>
            <form onSubmit={handleCreateUser} className="row" style={{ marginBottom: 12 }}>
              <input className="input" style={{ flex: 1, minWidth: 110 }} placeholder="username" value={newUser} onChange={(e) => setNewUser(e.target.value)} required />
              <input className="input" style={{ flex: 1, minWidth: 110 }} type="password" minLength={8} placeholder="password (>=8)" value={newUserPw} onChange={(e) => setNewUserPw(e.target.value)} required />
              <select className="select" style={{ width: 110 }} value={newUserRole} onChange={(e) => setNewUserRole(e.target.value as "admin" | "operator" | "viewer")}>
                <option value="operator">operator</option>
                <option value="viewer">viewer</option>
                <option value="admin">admin</option>
              </select>
              <button className="btn btn-primary btn-sm" type="submit">Thêm</button>
            </form>
            <div className="row" style={{ gap: 6 }}>
              {users.map((u) => (
                <span key={u.id} className="badge badge-muted mono">
                  {u.username} ({u.role})
                </span>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Audit Log */}
      <div className="card">
        <div className="card-title"><span className="row"><ScrollText size={15} /> Audit Log ({total})</span></div>
        <form
          className="row"
          style={{ marginBottom: 12 }}
          onSubmit={(e) => { e.preventDefault(); setPage(1); void loadLogs(1); }}
        >
          <input className="input" style={{ maxWidth: 200 }} placeholder="Lọc action (vd: release.)" value={actionFilter} onChange={(e) => setActionFilter(e.target.value)} />
          <input className="input" style={{ maxWidth: 180 }} placeholder="Lọc actor (vd: admin)" value={actorFilter} onChange={(e) => setActorFilter(e.target.value)} />
          <button className="btn" type="submit"><Search size={14} /> Lọc</button>
        </form>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Thời gian</th>
                <th>Actor</th>
                <th>Action</th>
                <th>Target</th>
                <th>Chi tiết</th>
                <th>IP</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((lg) => (
                <tr key={lg.id}>
                  <td className="mono" style={{ whiteSpace: "nowrap" }}>{formatTime(lg.created_at)}</td>
                  <td className="mono">{lg.actor}</td>
                  <td><span className="badge badge-muted mono">{lg.action}</span></td>
                  <td className="mono">{lg.target || "—"}</td>
                  <td style={{ fontSize: 12, color: "var(--text-muted)" }}>{lg.detail || "—"}</td>
                  <td className="mono" style={{ fontSize: 11.5, color: "var(--text-dim)" }}>{lg.ip_address}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {totalPages > 1 && (
          <div className="row" style={{ justifyContent: "space-between", marginTop: 10 }}>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>Trang {page} / {totalPages}</span>
            <div className="row">
              <button className="btn btn-sm" disabled={page <= 1} onClick={() => { const p = page - 1; setPage(p); void loadLogs(p); }}>Trước</button>
              <button className="btn btn-sm" disabled={page >= totalPages} onClick={() => { const p = page + 1; setPage(p); void loadLogs(p); }}>Sau</button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
