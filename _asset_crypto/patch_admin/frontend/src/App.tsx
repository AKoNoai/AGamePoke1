import { useCallback, useEffect, useState } from "react";
import {
  FolderLock,
  Gamepad2,
  Gift,
  KeyRound,
  Layers,
  LayoutDashboard,
  LogOut,
  ScrollText,
  Server,
  ShieldCheck,
  Users,
} from "lucide-react";
import { api, getToken, setToken } from "./api";
import { AssetsPage } from "./pages/AssetsPage";
import { AuditPage } from "./pages/AuditPage";
import { GiftcodesEventsPage } from "./pages/GiftcodesEventsPage";
import { KeysPage } from "./pages/KeysPage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { PlayersMailPage } from "./pages/PlayersMailPage";
import { ReleasesPage } from "./pages/ReleasesPage";
import { ServersNoticesPage } from "./pages/ServersNoticesPage";
import type { UserOut } from "./types";

type Tab =
  | "overview"
  | "releases"
  | "assets"
  | "keys"
  | "servers"
  | "giftcodes"
  | "players"
  | "audit";

interface Toast {
  id: number;
  msg: string;
  ok: boolean;
}

export function App() {
  const [user, setUser] = useState<UserOut | null>(null);
  const [checking, setChecking] = useState(true);
  const [tab, setTab] = useState<Tab>("overview");
  const [assetVersion, setAssetVersion] = useState<string | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);

  const notify = useCallback((msg: string, ok = true) => {
    const id = Date.now() + Math.random();
    setToasts((prev) => [...prev.slice(-3), { id, msg, ok }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  useEffect(() => {
    const onUnauth = () => setUser(null);
    window.addEventListener("pmac:unauthorized", onUnauth);
    if (getToken()) {
      api
        .me()
        .then(setUser)
        .catch(() => setToken(null))
        .finally(() => setChecking(false));
    } else {
      setChecking(false);
    }
    return () => window.removeEventListener("pmac:unauthorized", onUnauth);
  }, []);

  function logout() {
    setToken(null);
    setUser(null);
  }

  if (checking) {
    return (
      <div className="login-wrap">
        <div style={{ color: "var(--text-muted)" }}>Đang khởi tạo phiên làm việc...</div>
      </div>
    );
  }

  if (!user) {
    return <LoginPage onSuccess={(u) => { setUser(u); setTab("overview"); }} />;
  }

  const cdnNav: { id: Tab; label: string; icon: typeof LayoutDashboard }[] = [
    { id: "overview", label: "Tổng quan", icon: LayoutDashboard },
    { id: "releases", label: "Phiên bản (Releases)", icon: Layers },
    { id: "assets", label: "Kho Asset & Mã hóa", icon: FolderLock },
    { id: "keys", label: "Khóa & Xoay khóa", icon: KeyRound },
  ];

  const liveopsNav: { id: Tab; label: string; icon: typeof LayoutDashboard }[] = [
    { id: "servers", label: "Server & Thông báo", icon: Server },
    { id: "giftcodes", label: "Giftcode & Sự kiện", icon: Gift },
    { id: "players", label: "Người chơi & Thư quà", icon: Users },
    { id: "audit", label: "Audit Log & CDN", icon: ScrollText },
  ];

  const sectionLabelStyle = {
    fontSize: 10.5,
    fontWeight: 700,
    letterSpacing: "0.08em",
    color: "var(--text-dim)",
    padding: "10px 10px 4px",
    textTransform: "uppercase" as const,
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">
            <ShieldCheck size={19} />
          </div>
          <div>
            <h1>PokeMew Admin</h1>
            <span>PMAC v1 &middot; LiveOps GM</span>
          </div>
        </div>

        <nav className="nav-list">
          <div style={sectionLabelStyle}>Patch &amp; CDN</div>
          {cdnNav.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              className={`nav-item${tab === id ? " active" : ""}`}
              onClick={() => setTab(id)}
            >
              <Icon size={16} />
              <span>{label}</span>
            </button>
          ))}

          <div style={{ ...sectionLabelStyle, marginTop: 6 }}>LiveOps &amp; GM</div>
          {liveopsNav.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              className={`nav-item${tab === id ? " active" : ""}`}
              onClick={() => setTab(id)}
            >
              <Icon size={16} />
              <span>{label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <a
            href="/play"
            target="_blank"
            rel="noreferrer"
            className="btn btn-primary"
            style={{ width: "100%", textDecoration: "none" }}
          >
            <Gamepad2 size={15} /> Mở Game Client (/play)
          </a>
          <div className="user-pill">
            <div>
              <div className="mono" style={{ fontWeight: 600, fontSize: 12.5 }}>{user.username}</div>
              <span className="badge badge-info" style={{ fontSize: 10.5 }}>{user.role}</span>
            </div>
            <button className="btn btn-sm" title="Đăng xuất" onClick={logout}>
              <LogOut size={13} />
            </button>
          </div>
        </div>
      </aside>

      <main className="main-area">
        {tab === "overview" && (
          <OverviewPage user={user} notify={notify} onNavigate={(t) => setTab(t)} />
        )}
        {tab === "releases" && (
          <ReleasesPage
            user={user}
            notify={notify}
            onOpenAssets={(ver) => {
              setAssetVersion(ver);
              setTab("assets");
            }}
          />
        )}
        {tab === "assets" && (
          <AssetsPage user={user} initialVersion={assetVersion} notify={notify} />
        )}
        {tab === "keys" && <KeysPage user={user} notify={notify} />}
        {tab === "servers" && <ServersNoticesPage user={user} notify={notify} />}
        {tab === "giftcodes" && <GiftcodesEventsPage user={user} notify={notify} />}
        {tab === "players" && <PlayersMailPage user={user} notify={notify} />}
        {tab === "audit" && <AuditPage user={user} notify={notify} />}
      </main>

      {toasts.length > 0 && (
        <div className="toast-stack">
          {toasts.map((t) => (
            <div key={t.id} className={`toast ${t.ok ? "ok" : "err"}`}>
              {t.msg}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
