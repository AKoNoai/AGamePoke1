import { useEffect, useState, type FormEvent } from "react";
import { CheckCircle2, Download, KeyRound, RefreshCw, ShieldAlert } from "lucide-react";
import { api, formatTime } from "../api";
import type { KeyOut, ReleaseOut, UserOut } from "../types";

interface Props {
  user: UserOut;
  notify: (msg: string, ok?: boolean) => void;
}

export function KeysPage({ user, notify }: Props) {
  const [keys, setKeys] = useState<KeyOut[]>([]);
  const [drafts, setDrafts] = useState<ReleaseOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [note, setNote] = useState("");
  const [reencVer, setReencVer] = useState("");
  const [reencMode, setReencMode] = useState<"full" | "head">("full");
  const [busy, setBusy] = useState(false);

  const isAdmin = user.role === "admin";

  async function load() {
    setLoading(true);
    try {
      const [ks, rels] = await Promise.all([api.listKeys(), api.listReleases()]);
      setKeys(ks);
      const d = rels.filter((r) => r.status === "draft");
      setDrafts(d);
      if (d.length > 0 && !reencVer) setReencVer(d[0].version);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Không tải được danh sách khóa", false);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function handleRotate(e: FormEvent) {
    e.preventDefault();
    if (!confirm("Sinh khóa 256-bit mới (key_id tăng +1) và đặt làm khóa mặc định? Khóa cũ vẫn được giữ để client đọc file cũ.")) {
      return;
    }
    setBusy(true);
    try {
      const created = await api.rotateKey(note.trim());
      notify(`Đã tạo và kích hoạt key_id = ${created.key_id}. Hãy tải pmac_key_gen.h mới và build lại libpm_asset.so!`);
      setNote("");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Xoay khóa thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleActivate(keyId: number) {
    setBusy(true);
    try {
      await api.activateKey(keyId);
      notify(`Đã chuyển khóa mặc định sang key_id = ${keyId}`);
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Đổi khóa thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleExportHeader() {
    try {
      await api.exportHeader();
      notify("Đã tải pmac_key_gen.h (mask làm rối mới ngẫu nhiên)");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Xuất header thất bại", false);
    }
  }

  async function handleReencrypt(e: FormEvent) {
    e.preventDefault();
    if (!reencVer) return;
    if (!confirm(`Mã hóa lại toàn bộ asset trong bản nháp "${reencVer}" sang khóa active hiện tại?`)) return;
    setBusy(true);
    try {
      const res = await api.reencryptRelease(reencVer, {
        mode: reencMode,
        nonce_mode: "deterministic",
      });
      notify(
        `Release ${res.version}: đã mã hóa lại ${res.reencrypted}/${res.total_assets} file sang key #${res.target_key_id}`
      );
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Mã hóa lại thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y">
      <div className="page-header">
        <div>
          <h2>Quản lý khóa &amp; Xoay khóa (Key Rotation)</h2>
          <p>Hỗ trợ nhiều <code>key_id</code> song song để nâng cấp khóa mà không làm gãy asset cũ.</p>
        </div>
        {isAdmin && (
          <button className="btn btn-primary" onClick={() => void handleExportHeader()}>
            <Download size={15} /> Tải pmac_key_gen.h (làm rối)
          </button>
        )}
      </div>

      <div className="alert alert-info">
        <ShieldAlert size={16} style={{ flexShrink: 0, marginTop: 2 }} />
        <span>
          <strong>Bảo mật:</strong> Khóa bí mật 256-bit (<code>key_hex</code>) <strong>không bao giờ</strong> được lưu vào database hay trả qua HTTP API.
          Giao diện chỉ hiển thị SHA-256 fingerprint và chỉ admin mới được xuất file C header <code>pmac_key_gen.h</code> đã tách mask XOR/ADD/ROR.
        </span>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>key_id</th>
              <th>Trạng thái</th>
              <th>SHA-256 Fingerprint</th>
              <th>Asset đang dùng</th>
              <th>Ghi chú</th>
              <th>Ngày tạo</th>
              <th>Thao tác</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={7}>Đang tải...</td></tr>
            ) : (
              keys.map((k) => (
                <tr key={k.key_id}>
                  <td className="mono" style={{ fontWeight: 700 }}>#{k.key_id}</td>
                  <td>
                    {k.is_active ? (
                      <span className="badge badge-success">
                        <CheckCircle2 size={11} /> Active
                      </span>
                    ) : (
                      <span className="badge badge-muted">Legacy (verify/decrypt)</span>
                    )}
                  </td>
                  <td className="mono" title={k.fingerprint}>{k.fingerprint_short}&hellip;</td>
                  <td className="mono">{k.asset_count.toLocaleString("vi-VN")}</td>
                  <td>{k.note || "—"}</td>
                  <td className="mono">{formatTime(k.created_at)}</td>
                  <td>
                    {isAdmin && !k.is_active && (
                      <button className="btn btn-sm" disabled={busy} onClick={() => void handleActivate(k.key_id)}>
                        Đặt Active
                      </button>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {isAdmin && (
        <div className="grid-2">
          <div className="card">
            <div className="card-title">
              <span className="row"><KeyRound size={15} /> Xoay khóa mới (Rotate Key)</span>
            </div>
            <form onSubmit={handleRotate}>
              <div className="field">
                <label>Ghi chú phiên bản khóa</label>
                <input
                  className="input"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="vd: season-2-2026"
                />
              </div>
              <button className="btn btn-warning" disabled={busy}>
                <KeyRound size={14} /> {busy ? "Đang tạo..." : "Sinh key_id mới & kích hoạt"}
              </button>
            </form>
            <p style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 10, marginBottom: 0 }}>
              Quy trình chuẩn: 1) Sinh key mới &rarr; 2) Tải <code>pmac_key_gen.h</code> &amp; build APK mới phát hành trước &rarr; 3) Mã hóa release asset mới bằng key mới.
            </p>
          </div>

          <div className="card">
            <div className="card-title">
              <span className="row"><RefreshCw size={15} /> Re-encrypt bản nháp sang khóa Active</span>
            </div>
            {drafts.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
                Chưa có release ở trạng thái <code>draft</code>. Clone một release trước để re-encrypt.
              </div>
            ) : (
              <form onSubmit={handleReencrypt}>
                <div className="row" style={{ marginBottom: 12 }}>
                  <select className="select mono" style={{ flex: 1 }} value={reencVer} onChange={(e) => setReencVer(e.target.value)}>
                    {drafts.map((d) => (
                      <option key={d.id} value={d.version}>
                        {d.version} ({d.file_count.toLocaleString("vi-VN")} file)
                      </option>
                    ))}
                  </select>
                  <select className="select" style={{ width: 130 }} value={reencMode} onChange={(e) => setReencMode(e.target.value as "full" | "head")}>
                    <option value="full">full</option>
                    <option value="head">head-16k</option>
                  </select>
                </div>
                <button className="btn btn-primary" disabled={busy}>
                  <RefreshCw size={14} /> {busy ? "Đang re-encrypt..." : "Chạy Re-encrypt"}
                </button>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
