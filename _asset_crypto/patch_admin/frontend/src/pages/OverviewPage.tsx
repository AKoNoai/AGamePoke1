import { useEffect, useState } from "react";
import {
  Cpu,
  Database,
  ExternalLink,
  HardDrive,
  KeyRound,
  Layers,
  RefreshCw,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { api, formatBytes, formatTime } from "../api";
import type { DashboardStats, UserOut } from "../types";

interface Props {
  user: UserOut;
  notify: (msg: string, ok?: boolean) => void;
  onNavigate: (tab: "releases" | "assets" | "keys" | "audit") => void;
}

export function OverviewPage({ user, notify, onNavigate }: Props) {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const canOperate = user.role === "admin" || user.role === "operator";
  const isAdmin = user.role === "admin";

  async function load() {
    setLoading(true);
    try {
      setStats(await api.stats());
    } catch (err) {
      notify(err instanceof Error ? err.message : "Không tải được thống kê", false);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function handleRollback(channel: string, prev: string | null) {
    if (!prev) return;
    if (!confirm(`Rollback kênh "${channel}" về phiên bản "${prev}"?`)) return;
    setBusy(true);
    try {
      await api.rollbackChannel(channel);
      notify(`Đã rollback kênh ${channel} về ${prev}`);
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Rollback thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleGc() {
    if (!confirm("Xóa toàn bộ file blob mồ côi không còn thuộc release nào?")) return;
    setBusy(true);
    try {
      const res = await api.gcStorage();
      notify(`Đã dọn ${res.removed_blobs} blob, giải phóng ${formatBytes(res.freed_bytes)}`);
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Dọn blob thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  if (loading && !stats) {
    return <div className="card">Đang tải dữ liệu tổng quan...</div>;
  }
  if (!stats) {
    return <div className="card">Không có dữ liệu.</div>;
  }

  const extEntries = Object.entries(stats.extension_breakdown);
  const maxExt = extEntries.length ? Math.max(...extEntries.map(([, v]) => v)) : 1;

  return (
    <div className="space-y">
      <div className="page-header">
        <div>
          <h2>Tổng quan hệ thống Patch &amp; CDN</h2>
          <p>Theo dõi kênh phát hành, trạng thái khóa PMAC v1 và dung lượng lưu trữ chống trùng lặp.</p>
        </div>
        <div className="row">
          {isAdmin && (
            <button className="btn" onClick={handleGc} disabled={busy}>
              <Trash2 size={14} /> Dọn blob mồ côi
            </button>
          )}
          <button className="btn" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={14} /> Làm mới
          </button>
        </div>
      </div>

      <div className="grid-4">
        <div className="card">
          <div className="kpi-label">
            <span>Khóa đang kích hoạt</span>
            <KeyRound size={15} color="var(--primary)" />
          </div>
          <div className="kpi-value mono">key_id = {stats.active_key_id}</div>
          <div className="kpi-sub">
            Tổng {stats.total_keys} khóa &middot;{" "}
            <a href="#keys" onClick={(e) => { e.preventDefault(); onNavigate("keys"); }}>
              Quản lý / xoay khóa
            </a>
          </div>
        </div>

        <div className="card">
          <div className="kpi-label">
            <span>Phiên bản Release</span>
            <Layers size={15} color="var(--success)" />
          </div>
          <div className="kpi-value">{stats.total_releases}</div>
          <div className="kpi-sub">
            {stats.published_releases} đã phát hành &middot; {stats.draft_releases} bản nháp
          </div>
        </div>

        <div className="card">
          <div className="kpi-label">
            <span>Dung lượng đĩa (Dedup)</span>
            <HardDrive size={15} color="var(--warning)" />
          </div>
          <div className="kpi-value">{formatBytes(stats.disk_blob_bytes)}</div>
          <div className="kpi-sub">
            {stats.unique_blobs.toLocaleString("vi-VN")} blob &middot; tiết kiệm{" "}
            <strong style={{ color: "var(--success)" }}>{formatBytes(stats.dedup_saved_bytes)}</strong>
          </div>
        </div>

        <div className="card">
          <div className="kpi-label">
            <span>Engine mật mã &amp; DB</span>
            <Cpu size={15} color="var(--purple)" />
          </div>
          <div className="kpi-value" style={{ fontSize: 17, marginTop: 10 }}>
            {stats.crypto_backend}
          </div>
          <div className="kpi-sub" style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Database size={12} /> {stats.database_dialect.toUpperCase()} &middot;{" "}
            {stats.total_asset_refs.toLocaleString("vi-VN")} refs
          </div>
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Kênh phát hành CDN (Channels)</span>
            <button className="btn btn-sm" onClick={() => onNavigate("releases")}>
              Quản lý Release
            </button>
          </div>
          <div className="space-y" style={{ gap: 10 }}>
            {stats.channels.map((ch) => (
              <div
                key={ch.name}
                style={{
                  background: "var(--surface-2)",
                  border: "1px solid var(--border)",
                  borderRadius: 9,
                  padding: 14,
                }}
              >
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                  <div className="row">
                    <span className={ch.name === "prod" ? "badge badge-success" : "badge badge-info"}>
                      {ch.name.toUpperCase()}
                    </span>
                    <span className="mono" style={{ fontWeight: 700, fontSize: 14 }}>
                      {ch.active_version ?? "Chưa phát hành"}
                    </span>
                  </div>
                  <div className="row">
                    {ch.active_version && (
                      <a
                        className="btn btn-sm"
                        href={`/cdn/channels/${encodeURIComponent(ch.name)}/latest.json`}
                        target="_blank"
                        rel="noreferrer"
                      >
                        <ExternalLink size={12} /> latest.json
                      </a>
                    )}
                    {canOperate && ch.previous_version && (
                      <button
                        className="btn btn-sm btn-warning"
                        disabled={busy}
                        onClick={() => void handleRollback(ch.name, ch.previous_version)}
                      >
                        <RotateCcw size={12} /> Rollback &rarr; {ch.previous_version}
                      </button>
                    )}
                  </div>
                </div>
                <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  {ch.active_file_count.toLocaleString("vi-VN")} file &middot;{" "}
                  {formatBytes(ch.active_enc_bytes)} &middot; Cập nhật: {formatTime(ch.updated_at)} bởi{" "}
                  <code>{ch.updated_by}</code>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-title">
            <span>Phân bố định dạng asset (bản mới nhất)</span>
            <button className="btn btn-sm" onClick={() => onNavigate("assets")}>
              Mở kho Asset
            </button>
          </div>
          {extEntries.length === 0 ? (
            <div style={{ color: "var(--text-muted)", fontSize: 13 }}>
              Chưa có asset nào. Tạo release nháp rồi upload hoặc import thư mục asset.
            </div>
          ) : (
            extEntries.map(([ext, count]) => (
              <div className="bar-row" key={ext}>
                <span className="mono">{ext}</span>
                <div className="bar-track">
                  <div className="bar-fill" style={{ width: `${Math.max(3, (count / maxExt) * 100)}%` }} />
                </div>
                <span className="mono" style={{ textAlign: "right", color: "var(--text-muted)" }}>
                  {count.toLocaleString("vi-VN")}
                </span>
              </div>
            ))
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-title">
          <span>Nhật ký thao tác gần đây</span>
          <button className="btn btn-sm" onClick={() => onNavigate("audit")}>
            Xem tất cả
          </button>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Thời gian</th>
                <th>Người thực hiện</th>
                <th>Hành động</th>
                <th>Đối tượng</th>
                <th>Chi tiết</th>
              </tr>
            </thead>
            <tbody>
              {stats.recent_logs.length === 0 ? (
                <tr>
                  <td colSpan={5} style={{ color: "var(--text-muted)" }}>Chưa có log.</td>
                </tr>
              ) : (
                stats.recent_logs.map((lg) => (
                  <tr key={lg.id}>
                    <td className="mono" style={{ whiteSpace: "nowrap" }}>{formatTime(lg.created_at)}</td>
                    <td><code>{lg.actor}</code></td>
                    <td><span className="badge badge-muted mono">{lg.action}</span></td>
                    <td className="mono">{lg.target || "—"}</td>
                    <td style={{ color: "var(--text-muted)", fontSize: 12 }}>{lg.detail || "—"}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
