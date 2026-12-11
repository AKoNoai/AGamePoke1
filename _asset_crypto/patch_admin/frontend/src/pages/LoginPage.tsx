import { useState, type FormEvent } from "react";
import { Lock, ShieldCheck } from "lucide-react";
import { api, setToken } from "../api";
import type { UserOut } from "../types";

interface Props {
  onSuccess: (user: UserOut) => void;
}

export function LoginPage({ onSuccess }: Props) {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await api.login(username.trim(), password);
      setToken(res.access_token);
      onSuccess(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Đăng nhập thất bại");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="login-wrap">
      <div className="login-card">
        <div className="brand" style={{ paddingLeft: 0, paddingRight: 0 }}>
          <div className="brand-icon">
            <ShieldCheck size={20} />
          </div>
          <div>
            <h1>PokeMew Patch Admin</h1>
            <span>PMAC v1 &middot; ChaCha20 + Poly1305 CDN</span>
          </div>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="field">
            <label htmlFor="login-user">Tài khoản</label>
            <input
              id="login-user"
              className="input"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="login-pass">Mật khẩu</label>
            <input
              id="login-pass"
              className="input"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              placeholder="Nhập mật khẩu quản trị"
              required
            />
          </div>

          {error && (
            <div className="alert alert-danger" style={{ marginBottom: 12 }}>
              <span>{error}</span>
            </div>
          )}

          <button className="btn btn-primary" style={{ width: "100%", padding: "10px 14px" }} disabled={loading}>
            <Lock size={15} />
            {loading ? "Đang xác thực..." : "Đăng nhập"}
          </button>
        </form>

        <div className="alert alert-info" style={{ marginTop: 16 }}>
          <span>
            Lần chạy local đầu tiên chưa đặt <code>ADMIN_PASSWORD</code>, mật khẩu ngẫu nhiên được lưu tại{" "}
            <code>patch_admin/data/initial_admin_password.txt</code>.
          </span>
        </div>
      </div>
    </div>
  );
}
