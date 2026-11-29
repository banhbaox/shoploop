import { useEffect, useRef, useState } from "react";
import { api, useApi, type User } from "./api";
import { Loading, Page } from "./Analysis";
import { BarRows, HitRateChart, Legend, type HitBucket } from "./charts";
import { hours, money, pct, times } from "./format";

type Reference = {
  customers: { id: number; name: string }[];
  families: { id: number; name: string }[];
  work_centers: { id: number; code: string; name: string; factor: number }[];
};
type Option = { ratio: number; price: number; p_win: number; profit_if_won: number; expected_value: number; best: boolean };
type Evaluation = {
  std_cost: number; true_cost: number; overhead_ops: number; expected_scrap: number; best_price: number; basis: "customer" | "shop"; history: number;
  options: Option[]; lines: { code: string; name: string; hours: number; factor: number; corrected_hours: number }[];
};
type OpRow = { setup: string; run: string };
type Form = { customer_id: number; family_id: number; part_no: string; qty: string; material: string; osp: string; ops: Record<string, OpRow> };

// A realistic starting estimate, so the page opens with something to look at.
const EXAMPLE_OPS: Record<string, OpRow> = { SAW: { setup: "0.2", run: "1.8" }, MILL3: { setup: "2", run: "18" }, DEBUR: { setup: "0.2", run: "4.8" }, INSP: { setup: "0.5", run: "2.4" } };

const num = (s: string) => (s.trim() === "" ? 0 : Number(s));

export function Pricing() {
  const ref = useApi<Reference>("/reference");
  const hit = useApi<{ buckets: HitBucket[]; quotes: number }>("/hit-rate");
  const [form, setForm] = useState<Form | null>(null);
  const [result, setResult] = useState<Evaluation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [price, setPrice] = useState("");
  const priceEdited = useRef(false);
  const [note, setNote] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  useEffect(() => {
    if (!ref.data || form) return;
    const r = ref.data;
    setForm({
      customer_id: (r.customers.find((c) => c.name.startsWith("Kestrel")) ?? r.customers[0]).id,
      family_id: (r.families.find((f) => f.name.startsWith("Brackets")) ?? r.families[0]).id,
      part_no: "BR-2291", qty: "60", material: "1080", osp: "275",
      ops: Object.fromEntries(r.work_centers.map((w) => [w.code, EXAMPLE_OPS[w.code] ?? { setup: "", run: "" }])),
    });
  }, [ref.data, form]);

  const body = () => {
    if (!form || !ref.data) return null;
    const ops = ref.data.work_centers
      .map((w) => ({ work_center_id: w.id, setup_hrs: num(form.ops[w.code].setup), run_hrs: num(form.ops[w.code].run) }))
      .filter((o) => o.setup_hrs + o.run_hrs > 0);
    const b = { customer_id: form.customer_id, family_id: form.family_id, part_no: form.part_no, qty: num(form.qty), material: num(form.material), osp: num(form.osp), ops };
    const numbers = [b.qty, b.material, b.osp, ...ops.flatMap((o) => [o.setup_hrs, o.run_hrs])];
    if (numbers.some((n) => !Number.isFinite(n) || n < 0)) return "Use plain numbers, zero or higher, in every field.";
    if (!Number.isInteger(b.qty) || b.qty < 1) return "Quantity must be a whole number, 1 or more.";
    if (!ops.length) return "Enter hours for at least one operation.";
    if (!b.part_no.trim()) return "Enter a part number.";
    return b;
  };

  // Re-price shortly after the estimate changes.
  useEffect(() => {
    const b = body();
    if (b == null) return;
    if (typeof b === "string") { setError(b); setResult(null); return; }
    const t = setTimeout(() => {
      api<Evaluation>("/pricing/evaluate", b)
        .then((r) => { setResult(r); setError(null); if (!priceEdited.current) setPrice(String(Math.round(r.best_price))); })
        .catch((e: Error) => { setError(e.message); setResult(null); });
    }, 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [form]);

  if (!ref.data || !form) return <Loading error={ref.error} />;
  const set = (patch: Partial<Form>) => { setSent(null); setForm({ ...form, ...patch }); };
  const setOp = (code: string, patch: Partial<OpRow>) => set({ ops: { ...form.ops, [code]: { ...form.ops[code], ...patch } } });

  const send = async () => {
    const b = body();
    if (!b || typeof b === "string" || !(num(price) > 0)) { setError("Enter a price above zero before sending."); return; }
    setSending(true);
    try {
      await api("/quotes", { ...b, price: num(price), note });
      setSent(`${form.part_no} at ${money(num(price))} is waiting for a manager's approval.`);
      setNote("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSending(false);
    }
  };

  const chosen = result && num(price) > 0 ? result.options.reduce((a, o) => (Math.abs(o.price - num(price)) < Math.abs(a.price - num(price)) ? o : a)) : null;

  return (
    <Page title="Price a quote" intro="Enter an estimate. ShopLoop corrects it with what past jobs show, then finds the price with the best expected value: the chance of winning at that price times the profit if won.">
      <div className="cols">
        <div className="card stack">
          <div>
            <h2>The estimate</h2>
            <p className="sub">Hours are for the whole lot. Leave an operation blank if the part skips it.</p>
            <div className="form-grid">
              <div className="field"><label htmlFor="f-customer">Customer</label>
                <select id="f-customer" value={form.customer_id} onChange={(e) => set({ customer_id: Number(e.target.value) })}>
                  {ref.data.customers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select></div>
              <div className="field"><label htmlFor="f-family">Part family</label>
                <select id="f-family" value={form.family_id} onChange={(e) => set({ family_id: Number(e.target.value) })}>
                  {ref.data.families.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
                </select></div>
              <div className="field"><label htmlFor="f-part">Part number</label><input id="f-part" value={form.part_no} maxLength={40} onChange={(e) => set({ part_no: e.target.value })} /></div>
              <div className="field"><label htmlFor="f-qty">Quantity</label><input id="f-qty" inputMode="numeric" value={form.qty} onChange={(e) => set({ qty: e.target.value })} /></div>
              <div className="field"><label htmlFor="f-mat">Material ($)</label><input id="f-mat" inputMode="decimal" value={form.material} onChange={(e) => set({ material: e.target.value })} /></div>
              <div className="field"><label htmlFor="f-osp">Outside processing ($)</label><input id="f-osp" inputMode="decimal" value={form.osp} onChange={(e) => set({ osp: e.target.value })} /></div>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Operation</th><th>Setup h</th><th>Run h</th><th className="r">Past jobs ran</th><th className="r">Corrected h</th></tr></thead>
              <tbody>
                {ref.data.work_centers.map((w) => {
                  const total = num(form.ops[w.code].setup) + num(form.ops[w.code].run);
                  return (
                    <tr key={w.code}>
                      <td>{w.name}</td>
                      <td><input id={`op-${w.code}-setup`} className="cell-input" style={{ width: 72 }} inputMode="decimal" aria-label={`${w.name} setup hours`} value={form.ops[w.code].setup} onChange={(e) => setOp(w.code, { setup: e.target.value })} /></td>
                      <td><input id={`op-${w.code}-run`} className="cell-input" style={{ width: 72 }} inputMode="decimal" aria-label={`${w.name} run hours`} value={form.ops[w.code].run} onChange={(e) => setOp(w.code, { run: e.target.value })} /></td>
                      <td className="r">{times(w.factor)}</td>
                      <td className="r">{total > 0 && Number.isFinite(total) ? hours(total * w.factor) : "–"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card stack">
          <div>
            <h2>Price options</h2>
            <p className="sub">
              {result ? `Chance of winning comes from ${result.history} past quotes ${result.basis === "customer" ? "to this customer" : "across the shop (too few to this customer alone)"}.` : "Fill in the estimate to see prices."}
            </p>
            {error && <p className="error">{error}</p>}
            {result && (
              <>
                <div className="tiles" style={{ marginBottom: 14 }}>
                  <div className="tile"><div className="k">Standard cost</div><div className="v num" style={{ fontSize: 22 }}>{money(result.std_cost)}</div><div className="d">As quoted today</div></div>
                  <div className="tile"><div className="k">Likely true cost</div><div className="v num" style={{ fontSize: 22 }}>{money(result.true_cost)}</div>
                    <div className="d">{pct(result.true_cost / result.std_cost - 1)} higher</div></div>
                  <div className="tile"><div className="k">Best price</div><div className="v num" style={{ fontSize: 22 }}>{money(result.best_price)}</div>
                    <div className="d">Highest expected value</div></div>
                </div>
                <p className="sub" style={{ marginBottom: 10 }}>
                  True cost adds corrected hours, each work center's real burden, {money(result.overhead_ops)} of overhead operations this customer's jobs usually need, and {money(result.expected_scrap)} of expected scrap.
                </p>
                {(() => {
                  const best = result.options.find((o) => o.best)!;
                  return best.expected_value <= 0 || best.p_win < 0.15 ? (
                    <p className="pill warn" style={{ whiteSpace: "normal", borderRadius: 7, padding: "8px 12px", marginBottom: 12 }}>
                      ! No price in this range both covers the true cost and wins often. Check the estimate, or consider a no-bid.
                    </p>
                  ) : null;
                })()}
                <Legend items={[{ label: "Expected value at the best price", color: "var(--s1)" }, { label: "Other prices", color: "var(--s1-soft)" }, { label: "Expected loss", color: "var(--s2)" }]} />
                <BarRows rows={result.options.map((o) => ({
                  key: String(o.ratio), label: `${money(o.price)} · ${pct(o.p_win)} to win`, start: 0, end: o.expected_value,
                  color: o.expected_value < 0 ? "var(--s2)" : o.best ? "var(--s1)" : "var(--s1-soft)", value: money(o.expected_value), strong: o.best,
                  tip: <><b>{money(o.price)}{o.best ? " · best price" : ""}</b>{o.ratio.toFixed(2)}× standard cost<br />Chance of winning: {pct(o.p_win)}<br />Profit if won: {money(o.profit_if_won)}<br />Expected value: {money(o.expected_value)}</>,
                }))} />
              </>
            )}
          </div>
          {result && (
            <div className="stack" style={{ gap: 10 }}>
              <div className="form-grid">
                <div className="field"><label htmlFor="f-price">Price to quote ($)</label>
                  <input id="f-price" inputMode="decimal" value={price} onChange={(e) => { priceEdited.current = true; setSent(null); setPrice(e.target.value); }} /></div>
                <div className="field" style={{ gridColumn: "span 2" }}><label htmlFor="f-note">Note for the approver (optional)</label>
                  <input id="f-note" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} /></div>
              </div>
              {chosen && <p className="muted">Near {money(chosen.price)}: about {pct(chosen.p_win)} to win, {money(num(price) - result.true_cost)} profit if won.</p>}
              <div><button className="btn primary" onClick={send} disabled={sending}>Send for approval</button></div>
              {sent && <p className="notice">{sent} <a href="#/approvals">Open approvals</a></p>}
            </div>
          )}
        </div>
      </div>
      <div className="card">
        <h2>How price affects winning</h2>
        <p className="sub">Share of past quotes won at each price level, with the fitted curve the price options use. {hit.data ? `${hit.data.quotes} quotes with a known outcome.` : ""}</p>
        {hit.data ? <HitRateChart buckets={hit.data.buckets} /> : <Loading error={hit.error} />}
      </div>
    </Page>
  );
}

// ---------- approvals ----------

type Approval = {
  id: number; number: string; part_no: string; qty: number; quoted_price: number; quote_date: string; estimator: string;
  approval: "requested" | "approved" | "rejected"; approval_note: string | null; customer: string; family: string; std_cost: number;
  decided_by: string | null; ratio: number | null; p_win: number | null;
};

const APPROVAL_PILL = {
  requested: { cls: "info", text: "● Waiting" },
  approved: { cls: "good", text: "✓ Approved" },
  rejected: { cls: "crit", text: "✕ Rejected" },
};

export function Approvals({ user, onChange }: { user: User; onChange: () => void }) {
  const { data, error, reload } = useApi<Approval[]>("/approvals");
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [failed, setFailed] = useState<string | null>(null);
  if (!data) return <Loading error={error} />;

  const decide = async (id: number, decision: "approved" | "rejected") => {
    try {
      await api(`/approvals/${id}`, { decision, note: notes[id] ?? "" });
      setFailed(null);
    } catch (e) {
      setFailed((e as Error).message);
    }
    reload();
    onChange();
  };

  return (
    <Page title="Approvals" intro="Quotes sent from the pricing page wait here for a manager. This replaces the approval email: the price, the cost and the chance of winning are all in one place.">
      {failed && <p className="error">{failed}</p>}
      {data.length === 0 && (
        <div className="card">
          <h2>Nothing is waiting</h2>
          <p className="sub" style={{ marginBottom: 0 }}>Quotes appear here when an estimator sends one from <a href="#/pricing">Price a quote</a>.</p>
        </div>
      )}
      {data.map((q) => (
        <div className="card approval" key={q.id}>
          <div className="approval-head">
            <div>
              <h2>{q.number} · {q.part_no}</h2>
              <p className="muted">{q.customer} · {q.family} · {q.qty} pieces · from {q.estimator} on {q.quote_date}</p>
            </div>
            <span className={`pill ${APPROVAL_PILL[q.approval].cls}`}>{APPROVAL_PILL[q.approval].text}</span>
          </div>
          <div className="approval-facts num">
            <span>Price <b>{money(q.quoted_price)}</b></span>
            <span>Standard cost <b>{money(q.std_cost)}</b></span>
            <span>Price ÷ cost <b>{q.ratio ? `${q.ratio.toFixed(2)}×` : "–"}</b></span>
            <span>Chance of winning <b>{pct(q.p_win)}</b></span>
          </div>
          {q.approval_note && <p>“{q.approval_note}”</p>}
          {q.approval === "requested" && user.role === "manager" && (
            <div className="approval-actions">
              <input id={`note-${q.id}`} aria-label={`Note for ${q.number}`} placeholder="Add a note (optional)" maxLength={500} value={notes[q.id] ?? ""} onChange={(e) => setNotes({ ...notes, [q.id]: e.target.value })} />
              <button className="btn primary" onClick={() => decide(q.id, "approved")}>Approve</button>
              <button className="btn" onClick={() => decide(q.id, "rejected")}>Reject</button>
            </div>
          )}
          {q.approval === "requested" && user.role !== "manager" && <p className="muted">Waiting for a manager. Estimators can't approve quotes.</p>}
          {q.approval !== "requested" && q.decided_by && <p className="muted">Decided by {q.decided_by}.</p>}
        </div>
      ))}
    </Page>
  );
}
