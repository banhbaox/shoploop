import { useEffect, useState, type FormEvent } from "react";
import { api, clearSession, loadSession, saveSession, STATIC, useApi, type User } from "./api";
import { Customers, DataChecks, Estimates, Families, Jobs, Overview } from "./Analysis";
import { Approvals, Pricing } from "./Quoting";

const NAV = [
  { group: "Analysis", items: [["overview", "Overview"], ["estimates", "Estimate accuracy"], ["customers", "Customers"], ["families", "Part families"], ["jobs", "Jobs"]] },
  { group: "Quoting", items: [["pricing", "Price a quote"], ["approvals", "Approvals"]] },
  { group: "Records", items: [["checks", "Data checks"]] },
] as const;

function useRoute(): string {
  const read = () => window.location.hash.replace(/^#\/?/, "") || "overview";
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

function Mark() {
  return (
    <span className="brand-mark" aria-hidden="true">
      <svg width="18" height="18" viewBox="0 0 32 32">
        <path d="M7 16a9 9 0 1 1 9 9" fill="none" stroke="#fff" strokeWidth="4" strokeLinecap="round" />
        <path d="M16 20v10l-6-5z" fill="#fff" />
      </svg>
    </span>
  );
}

export default function App() {
  const [user, setUser] = useState<User | null>(loadSession);
  useEffect(() => {
    const out = () => { clearSession(); setUser(null); };
    window.addEventListener("shoploop:signed-out", out);
    return () => window.removeEventListener("shoploop:signed-out", out);
  }, []);
  // The live demo opens straight into the app. There is no login form to get wrong:
  // it starts as the estimator, and a button in the sidebar switches roles.
  const enterDemo = async (role: User["role"]) => {
    const r = await api<{ token: string; user: User }>("/auth/demo", { role });
    saveSession(r.token, r.user);
    setUser(r.user);
  };
  useEffect(() => {
    if (STATIC && !user) enterDemo("estimator");
  }, [user]);

  if (!user) return STATIC ? null : <SignIn onSignIn={setUser} />;
  const other = user.role === "estimator" ? "manager" : "estimator";
  return (
    <Shell
      user={user}
      action={STATIC ? { label: `Switch to ${other}`, run: () => enterDemo(other) } : { label: "Sign out", run: () => { clearSession(); setUser(null); } }}
    />
  );
}

function Shell({ user, action }: { user: User; action: { label: string; run: () => void } }) {
  const route = useRoute();
  const approvals = useApi<{ approval: string }[]>("/approvals");
  const waiting = approvals.data?.filter((a) => a.approval === "requested").length ?? 0;
  useEffect(() => { approvals.reload(); /* refresh the badge when moving between pages */ }, [route]); // eslint-disable-line react-hooks/exhaustive-deps

  const page = {
    overview: <Overview />, estimates: <Estimates />, customers: <Customers />, families: <Families />, jobs: <Jobs />,
    pricing: <Pricing />, approvals: <Approvals user={user} onChange={approvals.reload} />, checks: <DataChecks />,
  }[route] ?? <Overview />;

  return (
    <div className="shell">
      <aside className="side">
        <div className="brand"><Mark />ShopLoop</div>
        <nav className="nav" aria-label="Pages">
          {NAV.map((g) => (
            <div key={g.group} style={{ display: "contents" }}>
              <div className="nav-group">{g.group}</div>
              {g.items.map(([id, label]) => (
                <a key={id} href={`#/${id}`} className={route === id ? "on" : ""} aria-current={route === id ? "page" : undefined}>
                  {label}
                  {id === "approvals" && waiting > 0 && <span className="count" aria-label={`${waiting} waiting`}>{waiting}</span>}
                </a>
              ))}
            </div>
          ))}
        </nav>
        <div className="side-foot">
          <div className="synthetic">Demo data. Every customer, part and number here is made up.</div>
          <div className="user">
            <div><b>{user.name}</b><span>{user.role}</span></div>
            <button className="btn small" onClick={action.run}>{action.label}</button>
          </div>
        </div>
      </aside>
      <main className="main">{page}</main>
    </div>
  );
}

function SignIn({ onSignIn }: { onSignIn: (u: User) => void }) {
  const health = useApi<{ demo: boolean; static?: boolean }>("/health");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const finish = async (path: string, body: unknown) => {
    setBusy(true);
    try {
      const r = await api<{ token: string; user: User }>(path, body);
      saveSession(r.token, r.user);
      onSignIn(r.user);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };
  const submit = (e: FormEvent) => { e.preventDefault(); finish("/auth/login", { email, password }); };

  return (
    <div className="login">
      <div className="card login-card">
        <div className="brand" style={{ padding: 0 }}><Mark />ShopLoop</div>
        <div>
          <h1>{health.data?.static ? "Try the demo" : "Sign in"}</h1>
          <p className="muted">Quote-to-margin analysis for a job shop.</p>
        </div>
        {error && <p className="error">{error}</p>}
        {!health.data?.static && <form onSubmit={submit}>
          <div className="field"><label htmlFor="email">Email</label><input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
          <div className="field"><label htmlFor="password">Password</label><input id="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
          <button className="btn primary" disabled={busy}>Sign in</button>
        </form>}
        {health.data?.demo && (
          <>
            {!health.data.static && <div className="divider">or try the demo</div>}
            <div className="demo-btns">
              <button className="btn" disabled={busy} onClick={() => finish("/auth/demo", { role: "estimator" })}>Enter as estimator</button>
              <button className="btn" disabled={busy} onClick={() => finish("/auth/demo", { role: "manager" })}>Enter as manager</button>
            </div>
            <p className="muted" style={{ fontSize: 12 }}>Estimators price quotes and send them for approval. Managers approve or reject them. All data is made up.</p>
            {health.data.static && <p className="muted" style={{ fontSize: 12 }}>This live demo runs entirely in your browser, Python included. Anything you change resets when you reload the page.</p>}
          </>
        )}
      </div>
    </div>
  );
}
