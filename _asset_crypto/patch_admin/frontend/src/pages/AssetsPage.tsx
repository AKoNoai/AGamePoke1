import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import {
  Download,
  FileArchive,
  FolderInput,
  Search,
  ShieldCheck,
  Trash2,
  Upload,
} from "lucide-react";
import { api, downloadWithAuth, formatBytes } from "../api";
import type { AssetOut, InspectResult, KeyOut, ReleaseOut, UserOut } from "../types";

interface Props {
  user: UserOut;
  initialVersion?: string | null;
  notify: (msg: string, ok?: boolean) => void;
}

export function AssetsPage({ user, initialVersion, notify }: Props) {
  const [releases, setReleases] = useState<ReleaseOut[]>([]);
  const [keys, setKeys] = useState<KeyOut[]>([]);
  const [selectedVer, setSelectedVer] = useState<string>(initialVersion ?? "");

  const [assets, setAssets] = useState<AssetOut[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [ext, setExt] = useState("");
  const [filterKeyId, setFilterKeyId] = useState<string>("");
  const [loading, setLoading] = useState(false);

  // Upload options
  const [prefix, setPrefix] = useState("");
  const [mode, setMode] = useState<"full" | "head">("full");
  const [nonceMode, setNonceMode] = useState<"deterministic" | "random">("deterministic");
  const [uploadKeyId, setUploadKeyId] = useState<string>("");
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);

  // Local folder import
  const [importPath, setImportPath] = useState("D:\\PokeMew_Assets_Encrypted");
  const [includeObb, setIncludeObb] = useState(false);
  const [importing, setImporting] = useState(false);

  // Inspect
  const [inspectRes, setInspectRes] = useState<InspectResult | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const zipInputRef = useRef<HTMLInputElement>(null);
  const inspectInputRef = useRef<HTMLInputElement>(null);

  const canOperate = user.role === "admin" || user.role === "operator";
  const currentRelease = releases.find((r) => r.version === selectedVer) ?? null;
  const isDraft = currentRelease?.status === "draft";
  const pageSize = 50;

  async function loadMeta() {
    try {
      const [rels, ks] = await Promise.all([api.listReleases(), api.listKeys()]);
      setReleases(rels);
      setKeys(ks);
      if (initialVersion && rels.some((r) => r.version === initialVersion)) {
        setSelectedVer(initialVersion);
      } else if (!selectedVer && rels.length > 0) {
        setSelectedVer(rels[0].version);
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "Lỗi tải metadata", false);
    }
  }

  async function loadAssets(ver = selectedVer, pg = page) {
    if (!ver) {
      setAssets([]);
      setTotal(0);
      return;
    }
    setLoading(true);
    try {
      const res = await api.listAssets(ver, {
        q,
        ext,
        key_id: filterKeyId ? Number(filterKeyId) : null,
        page: pg,
        page_size: pageSize,
      });
      setAssets(res.items);
      setTotal(res.total);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Lỗi tải danh sách asset", false);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadMeta();
  }, [initialVersion]);

  useEffect(() => {
    setPage(1);
    void loadAssets(selectedVer, 1);
  }, [selectedVer, ext, filterKeyId]);

  async function doUploadFiles(fileList: File[]) {
    if (!selectedVer || !isDraft || fileList.length === 0) return;
    setUploading(true);
    try {
      const relPaths = fileList.map((f) => {
        const w = (f as File & { webkitRelativePath?: string }).webkitRelativePath;
        return w && w.length > 0 ? w : f.name;
      });
      const res = await api.uploadAssets(selectedVer, fileList, {
        relPaths,
        prefix,
        mode,
        nonce_mode: nonceMode,
        key_id: uploadKeyId ? Number(uploadKeyId) : null,
      });
      notify(
        `Đã nạp ${res.uploaded} file (${res.skipped_already_encrypted_imported} file đã có PMAC sẵn)` +
          (res.errors.length ? ` · ${res.errors.length} lỗi` : ""),
        res.errors.length === 0
      );
      if (res.errors.length) {
        notify(res.errors[0], false);
      }
      await Promise.all([loadMeta(), loadAssets(selectedVer, 1)]);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Upload thất bại", false);
    } finally {
      setUploading(false);
    }
  }

  async function doUploadZip(file: File) {
    if (!selectedVer || !isDraft) return;
    setUploading(true);
    try {
      const res = await api.uploadZip(selectedVer, file, {
        prefix,
        mode,
        nonce_mode: nonceMode,
        key_id: uploadKeyId ? Number(uploadKeyId) : null,
      });
      notify(
        `ZIP: đã nạp & mã hóa ${res.uploaded} file (${res.skipped_already_encrypted_imported} sẵn PMAC)` +
          (res.errors.length ? ` · ${res.errors.length} lỗi` : ""),
        res.errors.length === 0
      );
      await Promise.all([loadMeta(), loadAssets(selectedVer, 1)]);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Upload ZIP thất bại", false);
    } finally {
      setUploading(false);
    }
  }

  async function handleImportDir(e: FormEvent) {
    e.preventDefault();
    if (!selectedVer || !isDraft) return;
    setImporting(true);
    try {
      const res = await api.importDir(selectedVer, {
        source_dir: importPath.trim(),
        prefix,
        mode,
        nonce_mode: nonceMode,
        key_id: uploadKeyId ? Number(uploadKeyId) : null,
        include_obb: includeObb,
      });
      notify(
        `Import xong ${res.imported.toLocaleString("vi-VN")} file ` +
          `(${res.encrypted_new} mã hóa mới, ${res.reused_pmac} giữ PMAC, ${formatBytes(res.total_enc_bytes)})`
      );
      await Promise.all([loadMeta(), loadAssets(selectedVer, 1)]);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Import thư mục thất bại", false);
    } finally {
      setImporting(false);
    }
  }

  async function handleInspect(file: File) {
    try {
      setInspectRes(await api.inspectFile(file));
    } catch (err) {
      notify(err instanceof Error ? err.message : "Kiểm tra file thất bại", false);
    }
  }

  async function handleDelete(relPath: string) {
    if (!confirm(`Xóa "${relPath}" khỏi bản nháp ${selectedVer}?`)) return;
    try {
      await api.deleteAsset(selectedVer, relPath);
      notify(`Đã xóa ${relPath}`);
      await Promise.all([loadMeta(), loadAssets(selectedVer, page)]);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Xóa asset thất bại", false);
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    const items = Array.from(e.dataTransfer.files);
    if (items.length === 1 && items[0].name.toLowerCase().endsWith(".zip")) {
      void doUploadZip(items[0]);
    } else if (items.length > 0) {
      void doUploadFiles(items);
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="space-y">
      <div className="page-header">
        <div>
          <h2>Kho Asset &amp; Mã hóa tự động (PMAC v1)</h2>
          <p>
            Upload file lẻ / ZIP hoặc import thư mục server — file plaintext tự mã hóa, file đã có PMAC được xác thực tag Poly1305.
          </p>
        </div>
        <div className="row">
          <select
            className="select mono"
            style={{ width: 240 }}
            value={selectedVer}
            onChange={(e) => setSelectedVer(e.target.value)}
          >
            {releases.length === 0 && <option value="">(Chưa có release)</option>}
            {releases.map((r) => (
              <option key={r.id} value={r.version}>
                {r.version} ({r.status} · {r.file_count})
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Upload + Import + Inspect row */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span className="row"><Upload size={15} /> Upload &amp; tự động mã hóa</span>
            {currentRelease && (
              <span className={isDraft ? "badge badge-warning" : "badge badge-success"}>
                {isDraft ? "Draft (cho phép sửa)" : "Published (chỉ đọc)"}
              </span>
            )}
          </div>

          {!canOperate || !isDraft ? (
            <div className="alert alert-info">
              <span>
                {!currentRelease
                  ? "Hãy tạo một release Draft ở tab Releases trước khi upload."
                  : !isDraft
                  ? `Release ${selectedVer} đã publish (immutable). Hãy clone sang bản Draft mới để thêm/sửa asset.`
                  : "Tài khoản viewer chỉ có quyền xem."}
              </span>
            </div>
          ) : (
            <div className="space-y" style={{ gap: 10 }}>
              <div className="row">
                <div style={{ flex: 2, minWidth: 140 }}>
                  <input
                    className="input mono"
                    placeholder="Prefix (vd: DataAndroid)"
                    value={prefix}
                    onChange={(e) => setPrefix(e.target.value)}
                  />
                </div>
                <select className="select" style={{ flex: 1, minWidth: 110 }} value={mode} onChange={(e) => setMode(e.target.value as "full" | "head")}>
                  <option value="full">Mode: full</option>
                  <option value="head">Mode: head-16k</option>
                </select>
                <select className="select" style={{ flex: 1, minWidth: 130 }} value={nonceMode} onChange={(e) => setNonceMode(e.target.value as "deterministic" | "random")}>
                  <option value="deterministic">Nonce: deterministic</option>
                  <option value="random">Nonce: random</option>
                </select>
                <select className="select" style={{ width: 110 }} value={uploadKeyId} onChange={(e) => setUploadKeyId(e.target.value)}>
                  <option value="">Key: active</option>
                  {keys.map((k) => (
                    <option key={k.key_id} value={String(k.key_id)}>
                      #{k.key_id}{k.is_active ? " *" : ""}
                    </option>
                  ))}
                </select>
              </div>

              <div
                className={`dropzone${dragging ? " dragging" : ""}`}
                onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
                onDragLeave={() => setDragging(false)}
                onDrop={onDrop}
                onClick={() => fileInputRef.current?.click()}
              >
                <div style={{ fontWeight: 600, marginBottom: 4 }}>
                  {uploading ? "Đang upload & mã hóa ChaCha20..." : "Kéo thả file (hoặc .zip) vào đây"}
                </div>
                <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  File plaintext sẽ tự động mã hóa · File PMAC v1 hợp lệ được giữ nguyên (không mã hóa đè 2 lần)
                </div>
                <div className="row" style={{ justifyContent: "center", marginTop: 10 }} onClick={(e) => e.stopPropagation()}>
                  <button type="button" className="btn btn-sm btn-primary" disabled={uploading} onClick={() => fileInputRef.current?.click()}>
                    <Upload size={13} /> Chọn file lẻ
                  </button>
                  <button type="button" className="btn btn-sm" disabled={uploading} onClick={() => zipInputRef.current?.click()}>
                    <FileArchive size={13} /> Upload gói .ZIP
                  </button>
                </div>
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  hidden
                  onChange={(e) => {
                    if (e.target.files) void doUploadFiles(Array.from(e.target.files));
                    e.target.value = "";
                  }}
                />
                <input
                  ref={zipInputRef}
                  type="file"
                  accept=".zip"
                  hidden
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) void doUploadZip(f);
                    e.target.value = "";
                  }}
                />
              </div>
            </div>
          )}
        </div>

        <div className="space-y">
          {/* Server-side folder import */}
          <div className="card">
            <div className="card-title">
              <span className="row"><FolderInput size={15} /> Import nhanh từ thư mục trên server</span>
            </div>
            <form onSubmit={handleImportDir} className="space-y" style={{ gap: 8 }}>
              <input
                className="input mono"
                value={importPath}
                onChange={(e) => setImportPath(e.target.value)}
                placeholder="D:\PokeMew_Assets_Original"
                disabled={!canOperate || !isDraft || importing}
              />
              <div className="row" style={{ justifyContent: "space-between" }}>
                <label className="row" style={{ fontSize: 12.5, color: "var(--text-muted)", cursor: "pointer" }}>
                  <input type="checkbox" checked={includeObb} onChange={(e) => setIncludeObb(e.target.checked)} />
                  Kèm file <code>.obb</code>
                </label>
                <button className="btn btn-sm btn-primary" disabled={!canOperate || !isDraft || importing}>
                  {importing ? "Đang import..." : "Import thư mục"}
                </button>
              </div>
            </form>
          </div>

          {/* Inspect PMAC header */}
          <div className="card">
            <div className="card-title">
              <span className="row"><ShieldCheck size={15} /> Kiểm tra Header &amp; Tag Poly1305</span>
              <button className="btn btn-sm" onClick={() => inspectInputRef.current?.click()}>
                Chọn file kiểm tra
              </button>
              <input
                ref={inspectInputRef}
                type="file"
                hidden
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void handleInspect(f);
                  e.target.value = "";
                }}
              />
            </div>
            {inspectRes ? (
              <div
                className={
                  inspectRes.kind === "pmac_valid"
                    ? "alert alert-success"
                    : inspectRes.kind === "pmac_invalid"
                    ? "alert alert-danger"
                    : "alert alert-info"
                }
              >
                <div style={{ width: "100%" }}>
                  <div className="mono" style={{ fontWeight: 700 }}>
                    {inspectRes.filename} &middot; {inspectRes.kind.toUpperCase()}
                  </div>
                  <div style={{ fontSize: 12, marginTop: 3 }}>
                    {inspectRes.detail} &middot; disk={formatBytes(inspectRes.disk_size)}
                    {inspectRes.key_id != null && ` · key_id=#${inspectRes.key_id} · ${inspectRes.mode_name}`}
                    {inspectRes.plain_size != null && ` · plain=${formatBytes(inspectRes.plain_size)}`}
                  </div>
                  {inspectRes.nonce_hex && (
                    <div className="mono" style={{ fontSize: 11, opacity: 0.85, marginTop: 2 }}>
                      nonce: {inspectRes.nonce_hex}
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
                Chọn bất kỳ file <code>.ast</code>, <code>.jst</code>, <code>.tsv</code>, <code>.obb</code> để kiểm tra trạng thái mã hóa &amp; tag xác thực.
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Filter & Asset table */}
      <div className="card" style={{ padding: 14 }}>
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            setPage(1);
            void loadAssets(selectedVer, 1);
          }}
        >
          <input
            className="input mono"
            style={{ flex: 2, minWidth: 200 }}
            placeholder="Tìm theo đường dẫn (vd: DataAndroid/1000...)"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <select className="select" style={{ width: 120 }} value={ext} onChange={(e) => setExt(e.target.value)}>
            <option value="">Mọi đuôi</option>
            <option value=".ast">.ast</option>
            <option value=".jst">.jst</option>
            <option value=".fst">.fst</option>
            <option value=".bst">.bst</option>
            <option value=".nst">.nst</option>
            <option value=".obb">.obb</option>
            <option value=".txt">.txt</option>
            <option value=".chs">.CHS</option>
          </select>
          <select className="select" style={{ width: 120 }} value={filterKeyId} onChange={(e) => setFilterKeyId(e.target.value)}>
            <option value="">Mọi key_id</option>
            {keys.map((k) => (
              <option key={k.key_id} value={String(k.key_id)}>key #{k.key_id}</option>
            ))}
          </select>
          <button className="btn" type="submit">
            <Search size={14} /> Lọc
          </button>
          <span style={{ marginLeft: "auto", fontSize: 12.5, color: "var(--text-muted)" }}>
            Tổng: <strong className="mono">{total.toLocaleString("vi-VN")}</strong> file
          </span>
        </form>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Đường dẫn (rel_path)</th>
              <th>Key / Mode</th>
              <th>Size (gốc &rarr; mã hóa)</th>
              <th>MD5 mã hóa</th>
              <th>Nonce (96-bit)</th>
              <th>Thao tác</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={6}>Đang tải...</td></tr>
            ) : assets.length === 0 ? (
              <tr><td colSpan={6} style={{ color: "var(--text-muted)" }}>Không có asset nào khớp bộ lọc.</td></tr>
            ) : (
              assets.map((a) => (
                <tr key={a.id}>
                  <td className="mono">{a.rel_path}</td>
                  <td>
                    <span className="badge badge-purple mono">#{a.key_id}</span>{" "}
                    <span className="badge badge-muted">{a.mode_name}</span>
                  </td>
                  <td className="mono" style={{ whiteSpace: "nowrap" }}>
                    {formatBytes(a.plain_size)} &rarr; {formatBytes(a.enc_size)}
                  </td>
                  <td className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>{a.enc_md5}</td>
                  <td className="mono" style={{ fontSize: 11.5, color: "var(--text-dim)" }}>{a.nonce_hex}</td>
                  <td>
                    <div className="row" style={{ gap: 4 }}>
                      <button
                        className="btn btn-sm"
                        title="Tải blob đã mã hóa"
                        onClick={() =>
                          void downloadWithAuth(
                            `/cdn/releases/${encodeURIComponent(selectedVer)}/files/${a.rel_path
                              .split("/")
                              .map(encodeURIComponent)
                              .join("/")}${isDraft ? "?allow_draft=true" : ""}`,
                            a.rel_path.split("/").pop() || "asset.bin"
                          )
                        }
                      >
                        <Download size={12} />
                      </button>
                      {canOperate && isDraft && (
                        <button
                          className="btn btn-sm btn-danger"
                          onClick={() => void handleDelete(a.rel_path)}
                        >
                          <Trash2 size={12} />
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

      {totalPages > 1 && (
        <div className="row" style={{ justifyContent: "space-between" }}>
          <span style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
            Trang {page} / {totalPages}
          </span>
          <div className="row">
            <button
              className="btn btn-sm"
              disabled={page <= 1}
              onClick={() => { const p = page - 1; setPage(p); void loadAssets(selectedVer, p); }}
            >
              &larr; Trước
            </button>
            <button
              className="btn btn-sm"
              disabled={page >= totalPages}
              onClick={() => { const p = page + 1; setPage(p); void loadAssets(selectedVer, p); }}
            >
              Sau &rarr;
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
