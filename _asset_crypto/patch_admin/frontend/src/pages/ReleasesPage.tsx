import { useEffect, useState, type FormEvent } from "react";
import {
  Copy,
  Download,
  FolderOpen,
  GitCompare,
  Plus,
  Rocket,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { api, downloadWithAuth, formatBytes, formatTime } from "../api";
import type { ChannelOut, ReleaseDiffResponse, ReleaseOut, UserOut } from "../types";

interface Props {
  user: UserOut;
  notify: (msg: string, ok?: boolean) => void;
  onOpenAssets: (version: string) => void;
}

export function ReleasesPage({ user, notify, onOpenAssets }: Props) {
  const [releases, setReleases] = useState<ReleaseOut[]>([]);
  const [channels, setChannels] = useState<ChannelOut[]>([]);
  const [loading, setLoading] = useState(true);

  const [showCreate, setShowCreate] = useState(false);
  const [newVer, setNewVer] = useState("");
  const [minClient, setMinClient] = useState("69.0.0");
  const [notes, setNotes] = useState("");
  const [cloneFrom, setCloneFrom] = useState("");

  const [pubTarget, setPubTarget] = useState<ReleaseOut | null>(null);
  const [pubChannel, setPubChannel] = useState("prod");
  const [pubNotes, setPubNotes] = useState("");

  const [diffFrom, setDiffFrom] = useState("");
  const [diffTo, setDiffTo] = useState("");
  const [diffData, setDiffData] = useState<ReleaseDiffResponse | null>(null);
  const [busy, setBusy] = useState(false);

  const canOperate = user.role === "admin" || user.role === "operator";

  async function load() {
    setLoading(true);
    try {
      const [rels, chs] = await Promise.all([api.listReleases(), api.channels()]);
      setReleases(rels);
      setChannels(chs);
      if (rels.length >= 2 && !diffFrom && !diffTo) {
        setDiffTo(rels[0].version);
        setDiffFrom(rels[1].version);
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "Lỗi tải danh sách release", false);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const created = await api.createRelease({
        version: newVer.trim(),
        min_client_version: minClient.trim() || "69.0.0",
        notes: notes.trim(),
        clone_from: cloneFrom || null,
      });
      notify(
        cloneFrom
          ? `Đã tạo release ${created.version} (clone ${created.file_count} file từ ${cloneFrom})`
          : `Đã tạo release nháp ${created.version}`
      );
      setShowCreate(false);
      setNewVer("");
      setNotes("");
      setCloneFrom("");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Tạo release thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handlePublish(e: FormEvent) {
    e.preventDefault();
    if (!pubTarget) return;
    setBusy(true);
    try {
      await api.publishRelease(pubTarget.version, pubChannel, pubNotes || undefined);
      notify(`Đã phát hành ${pubTarget.version} lên kênh ${pubChannel.toUpperCase()}`);
      setPubTarget(null);
      setPubNotes("");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Phát hành thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleRollbackTo(channel: string, version: string) {
    if (!confirm(`Chuyển kênh "${channel}" về phiên bản "${version}"?`)) return;
    setBusy(true);
    try {
      await api.rollbackChannel(channel, version);
      notify(`Đã rollback kênh ${channel} về ${version}`);
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Rollback thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(version: string) {
    if (!confirm(`Xóa bản nháp "${version}"? (Các blob không dùng sẽ được dọn khi chạy GC)`)) return;
    setBusy(true);
    try {
      await api.deleteRelease(version);
      notify(`Đã xóa bản nháp ${version}`);
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Xóa thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleCompare() {
    if (!diffFrom || !diffTo || diffFrom === diffTo) {
      notify("Hãy chọn 2 phiên bản khác nhau để so sánh", false);
      return;
    }
    setBusy(true);
    try {
      setDiffData(await api.diffReleases(diffTo, diffFrom));
    } catch (err) {
      notify(err instanceof Error ? err.message : "So sánh thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function dl(url: string, fallback: string) {
    try {
      await downloadWithAuth(url, fallback);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Tải manifest thất bại", false);
    }
  }

  return (
    <div className="space-y">
      <div className="page-header">
        <div>
          <h2>Quản lý phiên bản (Releases)</h2>
          <p>
            Clone tức thì không nhân đôi dung lượng đĩa, phát hành immutable theo kênh và rollback 1 chạm.
          </p>
        </div>
        {canOperate && (
          <button
            className="btn btn-primary"
            onClick={() => {
              setCloneFrom(releases[0]?.version ?? "");
              setShowCreate(true);
            }}
          >
            <Plus size={15} /> Tạo / Clone Release
          </button>
        )}
      </div>

      {/* Active channel bar */}
      <div className="grid-2">
        {channels.map((ch) => (
          <div className="card" key={ch.name} style={{ padding: 14 }}>
            <div className="row" style={{ justifyContent: "space-between" }}>
              <div className="row">
                <span className={ch.name === "prod" ? "badge badge-success" : "badge badge-info"}>
                  {ch.name.toUpperCase()}
                </span>
                <span className="mono" style={{ fontWeight: 700 }}>
                  {ch.active_version ?? "—"}
                </span>
                {ch.previous_version && (
                  <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    (trước đó: <code>{ch.previous_version}</code>)
                  </span>
                )}
              </div>
              {canOperate && ch.previous_version && (
                <button
                  className="btn btn-sm btn-warning"
                  disabled={busy}
                  onClick={() => void handleRollbackTo(ch.name, ch.previous_version!)}
                >
                  <RotateCcw size={12} /> Rollback nhanh
                </button>
              )}
            </div>
          </div>
        ))}
      </div>

      {/* Releases table */}
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Version</th>
              <th>Trạng thái</th>
              <th>Kênh active</th>
              <th>Keys</th>
              <th>Số file</th>
              <th>Dung lượng mã hóa</th>
              <th>Manifest</th>
              <th>Thao tác</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={8}>Đang tải...</td>
              </tr>
            ) : releases.length === 0 ? (
              <tr>
                <td colSpan={8} style={{ color: "var(--text-muted)" }}>
                  Chưa có release nào. Nhấn <strong>Tạo / Clone Release</strong> để bắt đầu (ví dụ <code>73.0.274</code>).
                </td>
              </tr>
            ) : (
              releases.map((r) => {
                const draftQ = r.status === "draft" ? "&allow_draft=true" : "";
                const draftQ1 = r.status === "draft" ? "?allow_draft=true" : "";
                return (
                  <tr key={r.id}>
                    <td>
                      <div className="mono" style={{ fontWeight: 700 }}>{r.version}</div>
                      <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                        min: {r.min_client_version}
                        {r.parent_version ? ` · từ ${r.parent_version}` : ""}
                      </div>
                      {r.notes && (
                        <div style={{ fontSize: 11.5, color: "var(--text-dim)", maxWidth: 220 }}>
                          {r.notes}
                        </div>
                      )}
                    </td>
                    <td>
                      <span
                        className={
                          r.status === "published" ? "badge badge-success" : "badge badge-warning"
                        }
                      >
                        {r.status}
                      </span>
                      <div style={{ fontSize: 11, color: "var(--text-dim)", marginTop: 3 }}>
                        {formatTime(r.published_at ?? r.created_at)}
                      </div>
                    </td>
                    <td>
                      <div className="row" style={{ gap: 4 }}>
                        {r.active_channels.length === 0 ? (
                          <span style={{ color: "var(--text-dim)" }}>—</span>
                        ) : (
                          r.active_channels.map((c) => (
                            <span
                              key={c}
                              className={c === "prod" ? "badge badge-success" : "badge badge-info"}
                            >
                              {c}
                            </span>
                          ))
                        )}
                      </div>
                    </td>
                    <td>
                      {r.key_ids.length === 0 ? (
                        <span style={{ color: "var(--text-dim)" }}>—</span>
                      ) : (
                        r.key_ids.map((k) => (
                          <span key={k} className="badge badge-purple mono" style={{ marginRight: 4 }}>
                            #{k}
                          </span>
                        ))
                      )}
                    </td>
                    <td className="mono">{r.file_count.toLocaleString("vi-VN")}</td>
                    <td className="mono">
                      {formatBytes(r.total_enc_bytes)}
                      <div style={{ fontSize: 11, color: "var(--text-dim)" }}>
                        gốc: {formatBytes(r.total_plain_bytes)}
                      </div>
                    </td>
                    <td>
                      <div className="row" style={{ gap: 4 }}>
                        <button
                          className="btn btn-sm"
                          title="Tải patch_seed.tsv (MD5 file đã mã hóa)"
                          onClick={() =>
                            void dl(
                              `/cdn/releases/${encodeURIComponent(r.version)}/patch_seed.tsv?mode=encrypted${draftQ}`,
                              `patch_seed_${r.version}.encrypted.tsv`
                            )
                          }
                        >
                          <Download size={12} /> TSV
                        </button>
                        <button
                          className="btn btn-sm"
                          title="Tải patch_seed.tsv đã bọc mã hóa PMAC v1 sẵn cho APK assets/"
                          onClick={() =>
                            void dl(
                              `/cdn/releases/${encodeURIComponent(r.version)}/patch_seed.tsv?mode=encrypted&wrap_pmac=true${draftQ}`,
                              `patch_seed_${r.version}.pmac.tsv`
                            )
                          }
                        >
                          <Download size={12} /> PMAC
                        </button>
                        <button
                          className="btn btn-sm"
                          title="Tải manifest.json"
                          onClick={() =>
                            void dl(
                              `/cdn/releases/${encodeURIComponent(r.version)}/manifest.json${draftQ1}`,
                              `manifest_${r.version}.json`
                            )
                          }
                        >
                          JSON
                        </button>
                      </div>
                    </td>
                    <td>
                      <div className="row" style={{ gap: 4 }}>
                        <button className="btn btn-sm" onClick={() => onOpenAssets(r.version)}>
                          <FolderOpen size={12} /> Asset
                        </button>
                        {canOperate && (
                          <button
                            className="btn btn-sm"
                            title="Clone sang release nháp mới"
                            onClick={() => {
                              setCloneFrom(r.version);
                              setNewVer("");
                              setShowCreate(true);
                            }}
                          >
                            <Copy size={12} />
                          </button>
                        )}
                        {canOperate && r.file_count > 0 && (
                          <button
                            className="btn btn-sm btn-success"
                            onClick={() => {
                              setPubTarget(r);
                              setPubChannel("prod");
                              setPubNotes(r.notes);
                            }}
                          >
                            <Rocket size={12} /> Publish
                          </button>
                        )}
                        {canOperate && r.status === "draft" && (
                          <button
                            className="btn btn-sm btn-danger"
                            onClick={() => void handleDelete(r.version)}
                          >
                            <Trash2 size={12} />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Version Diff panel */}
      {releases.length >= 2 && (
        <div className="card">
          <div className="card-title">
            <span className="row"><GitCompare size={15} /> So sánh thay đổi (Delta Diff)</span>
          </div>
          <div className="row">
            <select className="select" style={{ maxWidth: 210 }} value={diffFrom} onChange={(e) => setDiffFrom(e.target.value)}>
              <option value="">-- Từ phiên bản --</option>
              {releases.map((r) => (
                <option key={r.id} value={r.version}>{r.version} ({r.status})</option>
              ))}
            </select>
            <span style={{ color: "var(--text-muted)" }}>&rarr;</span>
            <select className="select" style={{ maxWidth: 210 }} value={diffTo} onChange={(e) => setDiffTo(e.target.value)}>
              <option value="">-- Đến phiên bản --</option>
              {releases.map((r) => (
                <option key={r.id} value={r.version}>{r.version} ({r.status})</option>
              ))}
            </select>
            <button className="btn btn-primary" disabled={busy} onClick={() => void handleCompare()}>
              So sánh
            </button>
          </div>
        </div>
      )}

      {/* Create / Clone Modal */}
      {showCreate && (
        <div className="modal-backdrop" onClick={() => setShowCreate(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>Tạo phiên bản Release mới (Draft)</h3>
            <form onSubmit={handleCreate}>
              <div className="field">
                <label>Tên phiên bản (vd: 73.0.274, 73.0.275)</label>
                <input
                  className="input mono"
                  value={newVer}
                  onChange={(e) => setNewVer(e.target.value)}
                  placeholder="73.0.275"
                  pattern="[A-Za-z0-9._-]+"
                  required
                />
              </div>
              <div className="field">
                <label>Clone từ phiên bản (zero-copy, không nhân đôi đĩa)</label>
                <select className="select" value={cloneFrom} onChange={(e) => setCloneFrom(e.target.value)}>
                  <option value="">(Tạo trống — không clone)</option>
                  {releases.map((r) => (
                    <option key={r.id} value={r.version}>
                      {r.version} ({r.file_count.toLocaleString("vi-VN")} file, {r.status})
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>Phiên bản APK tối thiểu (min_client_version)</label>
                <input
                  className="input mono"
                  value={minClient}
                  onChange={(e) => setMinClient(e.target.value)}
                  required
                />
              </div>
              <div className="field">
                <label>Ghi chú phát hành</label>
                <textarea
                  className="textarea"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Mô tả thay đổi asset / sự kiện..."
                />
              </div>
              <div className="row" style={{ justifyContent: "flex-end" }}>
                <button type="button" className="btn" onClick={() => setShowCreate(false)}>
                  Hủy
                </button>
                <button type="submit" className="btn btn-primary" disabled={busy}>
                  {busy ? "Đang tạo..." : "Tạo Draft"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Publish Modal */}
      {pubTarget && (
        <div className="modal-backdrop" onClick={() => setPubTarget(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>Phát hành release <code className="mono">{pubTarget.version}</code></h3>
            <div className="alert alert-warning" style={{ marginBottom: 12 }}>
              <span>
                Sau khi publish, release <code>{pubTarget.version}</code> sẽ bị khóa (immutable) để đảm bảo rollback an toàn.
              </span>
            </div>
            <form onSubmit={handlePublish}>
              <div className="field">
                <label>Kênh đích (Channel)</label>
                <select className="select" value={pubChannel} onChange={(e) => setPubChannel(e.target.value)}>
                  <option value="prod">prod (Chính thức)</option>
                  <option value="staging">staging (Kiểm thử nội bộ)</option>
                </select>
              </div>
              <div className="field">
                <label>Ghi chú</label>
                <textarea className="textarea" value={pubNotes} onChange={(e) => setPubNotes(e.target.value)} />
              </div>
              <div className="row" style={{ justifyContent: "flex-end" }}>
                <button type="button" className="btn" onClick={() => setPubTarget(null)}>Hủy</button>
                <button type="submit" className="btn btn-primary" disabled={busy}>
                  <Rocket size={14} /> {busy ? "Đang phát hành..." : "Xác nhận Publish"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Diff Modal */}
      {diffData && (
        <div className="modal-backdrop" onClick={() => setDiffData(null)}>
          <div className="modal modal-lg" onClick={(e) => e.stopPropagation()}>
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>
                Diff: <code>{diffData.from_version}</code> &rarr; <code>{diffData.to_version}</code>
              </h3>
              <button className="btn btn-sm" onClick={() => setDiffData(null)}>Đóng</button>
            </div>
            <div className="row" style={{ marginBottom: 12 }}>
              <span className="badge badge-success">+{diffData.added_count} thêm</span>
              <span className="badge badge-warning">~{diffData.modified_count} sửa</span>
              <span className="badge badge-danger">-{diffData.removed_count} xóa</span>
              <span className="badge badge-info">
                Dung lượng tải delta: {formatBytes(diffData.download_bytes)}
              </span>
            </div>
            <div className="table-wrap" style={{ maxHeight: 420 }}>
              <table>
                <thead>
                  <tr>
                    <th>Loại</th>
                    <th>Đường dẫn</th>
                    <th>Size cũ &rarr; mới</th>
                    <th>Key</th>
                  </tr>
                </thead>
                <tbody>
                  {diffData.items.length === 0 ? (
                    <tr><td colSpan={4} style={{ color: "var(--text-muted)" }}>Hai phiên bản hoàn toàn giống nhau.</td></tr>
                  ) : (
                    diffData.items.map((it) => (
                      <tr key={`${it.change}:${it.rel_path}`}>
                        <td>
                          <span
                            className={
                              it.change === "added"
                                ? "badge badge-success"
                                : it.change === "modified"
                                ? "badge badge-warning"
                                : "badge badge-danger"
                            }
                          >
                            {it.change}
                          </span>
                        </td>
                        <td className="mono">{it.rel_path}</td>
                        <td className="mono">
                          {it.old_enc_size != null ? formatBytes(it.old_enc_size) : "—"} &rarr;{" "}
                          {it.new_enc_size != null ? formatBytes(it.new_enc_size) : "—"}
                        </td>
                        <td className="mono">{it.new_key_id ? `#${it.new_key_id}` : "—"}</td>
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
