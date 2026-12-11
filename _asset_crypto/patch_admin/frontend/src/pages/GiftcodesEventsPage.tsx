import { useEffect, useState, type FormEvent } from "react";
import { CalendarClock, Copy, Download, ExternalLink, Gift, Plus, Sparkles, Trash2 } from "lucide-react";
import { api, formatTime } from "../api";
import type { GameEventOut, GiftCodeOut, UserOut } from "../types";

interface Props {
  user: UserOut;
  notify: (msg: string, ok?: boolean) => void;
}

export function GiftcodesEventsPage({ user, notify }: Props) {
  const [codes, setCodes] = useState<GiftCodeOut[]>([]);
  const [codeTotal, setCodeTotal] = useState(0);
  const [codeQ, setCodeQ] = useState("");
  const [events, setEvents] = useState<GameEventOut[]>([]);
  const [busy, setBusy] = useState(false);

  // Giftcode form (single or batch)
  const [gcMode, setGcMode] = useState<"single" | "batch">("single");
  const [gcCode, setGcCode] = useState("");
  const [gcPrefix, setGcPrefix] = useState("MEW");
  const [gcCount, setGcCount] = useState("10");
  const [gcTitle, setGcTitle] = useState("Quà Tân Thủ");
  const [gcMaxUses, setGcMaxUses] = useState("0");
  const [gcScope, setGcScope] = useState("all");
  const [gcRewards, setGcRewards] = useState('[{"item_id":"diamond","qty":1000},{"item_id":"gold","qty":50000}]');
  const [lastBatch, setLastBatch] = useState<{ tag: string; codes: string[] } | null>(null);

  // Event form
  const [evKey, setEvKey] = useState("");
  const [evTitle, setEvTitle] = useState("");
  const [evType, setEvType] = useState<GameEventOut["event_type"]>("top_power");
  const [evScope, setEvScope] = useState("all");
  const [evStatus, setEvStatus] = useState<GameEventOut["status"]>("active");
  const [evDesc, setEvDesc] = useState("");
  const [evConfig, setEvConfig] = useState('{"multiplier": 2, "reward_tiers": [10000, 50000]}');

  const canOperate = user.role === "admin" || user.role === "operator";

  async function load(q = codeQ) {
    try {
      const [gcRes, evRes] = await Promise.all([
        api.listGiftcodes({ q, page: 1, page_size: 50 }),
        api.listEvents(),
      ]);
      setCodes(gcRes.items);
      setCodeTotal(gcRes.total);
      setEvents(evRes);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Lỗi tải Giftcode / Sự kiện", false);
    }
  }

  useEffect(() => {
    void load("");
  }, []);

  async function handleCreateGiftcode(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      if (gcMode === "single") {
        const res = await api.createGiftcode({
          code: gcCode.trim(),
          title: gcTitle.trim(),
          rewards_json: gcRewards,
          max_uses: Number(gcMaxUses) || 0,
          per_player_limit: 1,
          server_scope: gcScope.trim() || "all",
        });
        notify(`Đã tạo Giftcode ${res.code}`);
        setGcCode("");
      } else {
        const res = await api.generateGiftcodeBatch({
          prefix: gcPrefix.trim(),
          count: Math.min(500, Math.max(1, Number(gcCount) || 10)),
          random_length: 8,
          title: gcTitle.trim(),
          rewards_json: gcRewards,
          max_uses: Number(gcMaxUses) || 1,
          per_player_limit: 1,
          server_scope: gcScope.trim() || "all",
        });
        setLastBatch({ tag: res.batch_tag, codes: res.codes });
        notify(`Đã sinh ${res.created} mã (lô ${res.batch_tag})`);
      }
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Tạo giftcode thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateEvent(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const ev = await api.createEvent({
        event_key: evKey.trim(),
        title: evTitle.trim(),
        event_type: evType,
        description: evDesc.trim(),
        config_json: evConfig,
        server_scope: evScope.trim() || "all",
        status: evStatus,
        priority: 10,
      });
      notify(`Đã tạo sự kiện ${ev.event_key}`);
      setEvKey("");
      setEvTitle("");
      setEvDesc("");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Tạo sự kiện thất bại", false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y">
      <div className="page-header">
        <div>
          <h2>Giftcode &amp; Sự kiện (Events)</h2>
          <p>Tạo mã chung hoặc sinh hàng loạt mã dùng 1 lần, đổi quà atomic vào Hộp thư và cấu hình sự kiện JSON.</p>
        </div>
        <div className="row">
          <a className="btn btn-sm" href="/api/game/events" target="_blank" rel="noreferrer">
            <ExternalLink size={12} /> /api/game/events
          </a>
          <button className="btn btn-sm" onClick={() => void api.exportGiftcodesCsv()}>
            <Download size={12} /> Xuất toàn bộ CSV
          </button>
        </div>
      </div>

      {/* Giftcodes section */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span className="row"><Gift size={15} /> Tạo Giftcode</span>
            <div className="row" style={{ gap: 4 }}>
              <button type="button" className={`btn btn-sm ${gcMode === "single" ? "btn-primary" : ""}`} onClick={() => setGcMode("single")}>
                1 mã chung
              </button>
              <button type="button" className={`btn btn-sm ${gcMode === "batch" ? "btn-primary" : ""}`} onClick={() => { setGcMode("batch"); setGcMaxUses("1"); }}>
                <Sparkles size={12} /> Sinh hàng loạt
              </button>
            </div>
          </div>

          {!canOperate ? (
            <div className="alert alert-info">Tài khoản viewer chỉ có quyền xem.</div>
          ) : (
            <form onSubmit={handleCreateGiftcode}>
              {gcMode === "single" ? (
                <div className="row">
                  <div className="field" style={{ flex: 2 }}>
                    <label>Mã Giftcode (tự in hoa)</label>
                    <input className="input mono" value={gcCode} onChange={(e) => setGcCode(e.target.value)} placeholder="OPENSERVER2026" required />
                  </div>
                  <div className="field" style={{ flex: 1 }}>
                    <label>Lượt tối đa (0=vô hạn)</label>
                    <input className="input mono" type="number" min={0} value={gcMaxUses} onChange={(e) => setGcMaxUses(e.target.value)} />
                  </div>
                </div>
              ) : (
                <div className="row">
                  <div className="field" style={{ flex: 1 }}>
                    <label>Prefix</label>
                    <input className="input mono" value={gcPrefix} onChange={(e) => setGcPrefix(e.target.value)} required />
                  </div>
                  <div className="field" style={{ flex: 1 }}>
                    <label>Số lượng (1..500)</label>
                    <input className="input mono" type="number" min={1} max={500} value={gcCount} onChange={(e) => setGcCount(e.target.value)} />
                  </div>
                  <div className="field" style={{ flex: 1 }}>
                    <label>Lượt/mã</label>
                    <input className="input mono" type="number" min={0} value={gcMaxUses} onChange={(e) => setGcMaxUses(e.target.value)} />
                  </div>
                </div>
              )}

              <div className="row">
                <div className="field" style={{ flex: 2 }}>
                  <label>Tiêu đề quà</label>
                  <input className="input" value={gcTitle} onChange={(e) => setGcTitle(e.target.value)} />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>Server scope</label>
                  <input className="input mono" value={gcScope} onChange={(e) => setGcScope(e.target.value)} placeholder="all / S1,S2" />
                </div>
              </div>

              <div className="field">
                <label>Quà đính kèm (JSON — <code>diamond</code> &amp; <code>gold</code> tự cộng khi người chơi nhận thư)</label>
                <textarea className="textarea mono" value={gcRewards} onChange={(e) => setGcRewards(e.target.value)} required />
              </div>

              <button className="btn btn-primary" disabled={busy}>
                <Plus size={14} /> {gcMode === "single" ? "Tạo Giftcode" : `Sinh ${gcCount} mã ngẫu nhiên`}
              </button>
            </form>
          )}

          {lastBatch && (
            <div className="alert alert-success" style={{ marginTop: 12, flexDirection: "column" }}>
              <div className="row" style={{ justifyContent: "space-between", width: "100%" }}>
                <strong>Lô mới: <code>{lastBatch.tag}</code> ({lastBatch.codes.length} mã)</strong>
                <div className="row">
                  <button
                    className="btn btn-sm"
                    onClick={() => navigator.clipboard.writeText(lastBatch.codes.join("\n")).then(() => notify("Đã copy toàn bộ mã"))}
                  >
                    <Copy size={12} /> Copy
                  </button>
                  <button className="btn btn-sm" onClick={() => void api.exportGiftcodesCsv(lastBatch.tag)}>
                    <Download size={12} /> CSV
                  </button>
                </div>
              </div>
              <pre style={{ margin: "6px 0 0", maxHeight: 100, overflowY: "auto", width: "100%" }}>
                {lastBatch.codes.join("\n")}
              </pre>
            </div>
          )}
        </div>

        {/* Create Event */}
        <div className="card">
          <div className="card-title">
            <span className="row"><CalendarClock size={15} /> Tạo Sự kiện (Event)</span>
          </div>
          {!canOperate ? (
            <div className="alert alert-info">Tài khoản viewer chỉ có quyền xem.</div>
          ) : (
            <form onSubmit={handleCreateEvent}>
              <div className="row">
                <div className="field" style={{ flex: 1 }}>
                  <label>Event key (duy nhất)</label>
                  <input className="input mono" value={evKey} onChange={(e) => setEvKey(e.target.value)} placeholder="top_power_s2" required />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>Loại sự kiện</label>
                  <select className="select" value={evType} onChange={(e) => setEvType(e.target.value as GameEventOut["event_type"])}>
                    <option value="top_power">top_power (Đua Top)</option>
                    <option value="login_bonus">login_bonus (Điểm danh)</option>
                    <option value="x2_drop">x2_drop (Nhân đôi rơi đồ)</option>
                    <option value="recharge">recharge (Tích nạp)</option>
                    <option value="gacha_rate_up">gacha_rate_up (Tăng tỷ lệ quay)</option>
                    <option value="custom">custom</option>
                  </select>
                </div>
              </div>
              <div className="row">
                <div className="field" style={{ flex: 2 }}>
                  <label>Tên sự kiện</label>
                  <input className="input" value={evTitle} onChange={(e) => setEvTitle(e.target.value)} placeholder="Đua Top Lực Chiến 3 Ngày" required />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>Scope</label>
                  <input className="input mono" value={evScope} onChange={(e) => setEvScope(e.target.value)} />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>Trạng thái</label>
                  <select className="select" value={evStatus} onChange={(e) => setEvStatus(e.target.value as GameEventOut["status"])}>
                    <option value="active">active</option>
                    <option value="draft">draft</option>
                    <option value="paused">paused</option>
                  </select>
                </div>
              </div>
              <div className="field">
                <label>Mô tả ngắn</label>
                <input className="input" value={evDesc} onChange={(e) => setEvDesc(e.target.value)} placeholder="Top 1 nhận Koraidon Echo..." />
              </div>
              <div className="field">
                <label>Cấu hình sự kiện (JSON)</label>
                <textarea className="textarea mono" value={evConfig} onChange={(e) => setEvConfig(e.target.value)} required />
              </div>
              <button className="btn btn-primary" disabled={busy}>
                <Plus size={14} /> Tạo Sự kiện
              </button>
            </form>
          )}
        </div>
      </div>

      {/* Giftcode table */}
      <div className="card">
        <div className="card-title">
          <span>Danh sách Giftcode ({codeTotal})</span>
          <form className="row" onSubmit={(e) => { e.preventDefault(); void load(codeQ); }}>
            <input className="input mono" style={{ width: 200 }} placeholder="Tìm mã / tiêu đề..." value={codeQ} onChange={(e) => setCodeQ(e.target.value)} />
            <button className="btn btn-sm" type="submit">Tìm</button>
          </form>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Mã Code</th>
                <th>Tiêu đề / Lô</th>
                <th>Đã dùng / Giới hạn</th>
                <th>Scope</th>
                <th>Quà (JSON)</th>
                <th>Trạng thái</th>
                <th>Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {codes.length === 0 ? (
                <tr><td colSpan={7} style={{ color: "var(--text-muted)" }}>Chưa có giftcode.</td></tr>
              ) : (
                codes.map((c) => (
                  <tr key={c.id}>
                    <td className="mono" style={{ fontWeight: 700 }}>{c.code}</td>
                    <td>
                      <div>{c.title}</div>
                      {c.batch_tag && <div className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>{c.batch_tag}</div>}
                    </td>
                    <td className="mono">{c.used_count} / {c.max_uses === 0 ? "∞" : c.max_uses}</td>
                    <td className="mono">{c.server_scope}</td>
                    <td className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)", maxWidth: 260, overflow: "hidden", textOverflow: "ellipsis" }}>
                      {c.rewards_json}
                    </td>
                    <td>
                      <span className={c.is_active ? "badge badge-success" : "badge badge-muted"}>
                        {c.is_active ? "Active" : "Tắt"}
                      </span>
                    </td>
                    <td>
                      {canOperate && (
                        <div className="row" style={{ gap: 4 }}>
                          <button
                            className="btn btn-sm"
                            onClick={() => void api.toggleGiftcode(c.id, !c.is_active).then(() => load())}
                          >
                            {c.is_active ? "Tắt" : "Bật"}
                          </button>
                          <button
                            className="btn btn-sm btn-danger"
                            onClick={() => {
                              if (confirm(`Xóa mã ${c.code}?`)) void api.deleteGiftcode(c.id).then(() => load());
                            }}
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Events table */}
      <div className="card">
        <div className="card-title"><span>Danh sách Sự kiện ({events.length})</span></div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Event Key</th>
                <th>Tên &amp; Mô tả</th>
                <th>Loại</th>
                <th>Scope</th>
                <th>Trạng thái</th>
                <th>Cập nhật</th>
                <th>Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {events.length === 0 ? (
                <tr><td colSpan={7} style={{ color: "var(--text-muted)" }}>Chưa có sự kiện nào.</td></tr>
              ) : (
                events.map((ev) => (
                  <tr key={ev.id}>
                    <td className="mono" style={{ fontWeight: 700 }}>{ev.event_key}</td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{ev.title}</div>
                      {ev.description && <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{ev.description}</div>}
                    </td>
                    <td><span className="badge badge-purple mono">{ev.event_type}</span></td>
                    <td className="mono">{ev.server_scope}</td>
                    <td>
                      {canOperate ? (
                        <select
                          className="select"
                          style={{ width: 112, padding: "4px 6px", fontSize: 12 }}
                          value={ev.status}
                          onChange={(e) =>
                            void api
                              .updateEvent(ev.id, { status: e.target.value as GameEventOut["status"] })
                              .then(() => { notify(`Sự kiện ${ev.event_key} → ${e.target.value}`); void load(); })
                          }
                        >
                          <option value="draft">draft</option>
                          <option value="active">active</option>
                          <option value="paused">paused</option>
                          <option value="ended">ended</option>
                        </select>
                      ) : (
                        <span className="badge badge-info">{ev.status}</span>
                      )}
                    </td>
                    <td className="mono" style={{ fontSize: 11.5 }}>{formatTime(ev.updated_at)}</td>
                    <td>
                      {canOperate && (
                        <button
                          className="btn btn-sm btn-danger"
                          onClick={() => {
                            if (confirm(`Xóa sự kiện "${ev.event_key}"?`)) void api.deleteEvent(ev.id).then(() => load());
                          }}
                        >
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
    </div>
  );
}
