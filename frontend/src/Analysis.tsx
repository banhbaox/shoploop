import { useEffect, useState, type ReactNode } from "react";
import { useApi } from "./api";
import { BarRows, Legend, WhaleChart, type BarRow } from "./charts";
import { hours, money, overUnder, pct, signedMoney, times } from "./format";

// ---------- shared ----------

type Bridge = { quoted_margin: number; actual_margin: number; revenue: number | null; steps: { key: string; label: string; amount: number }[] };

export function Page({ title, intro, children }: { title: string; intro: string; children: ReactNode }) {
  return (
    <>
      <div className="page-head">
        <h1>{title}</h1>
        <p>{intro}</p>
      </div>
      <div className="stack">{children}</div>
    </>
  );
}

export function Loading({ error }: { error: string | null }) {
  return error ? <p className="error">{error}</p> : <p className="loading">Loading…</p>;
}

function Tile({ k, v, d }: { k: string; v: string; d?: string }) {
  return (
    <div className="tile">
      <div className="k">{k}</div>
      <div className="v num">{v}</div>
      {d && <div className="d">{d}</div>}
    </div>
  );
}

const BRIDGE_LEGEND = [
  { label: "Quoted and actual margin", color: "var(--total)" },
  { label: "Margin lost", color: "var(--s2)" },
  { label: "Margin gained", color: "var(--s3)" },
];

/** Quoted margin, then each change, then actual margin, as a waterfall. */
function BridgeChart({ bridge }: { bridge: Bridge }) {
  const share = (n: number) => (bridge.revenue ? ` · ${pct(n / bridge.revenue, 1)} of revenue` : "");
  let running = bridge.quoted_margin;
  const rows: BarRow[] = [
    { key: "quoted", label: "Quoted margin", start: 0, end: bridge.quoted_margin, color: "var(--total)", value: money(bridge.quoted_margin), strong: true,
      tip: <><b>Quoted margin</b>{money(bridge.quoted_margin)}{share(bridge.quoted_margin)}</> },
  ];
  for (const s of bridge.steps) {
    const start = running;
    running += s.amount;
    rows.push({
      key: s.key, label: s.label, start, end: running, color: s.amount < 0 ? "var(--s2)" : "var(--s3)", value: signedMoney(s.amount),
      tip: <><b>{s.label}</b>{signedMoney(s.amount)}{share(s.amount)}<br />Margin after this step: {money(running)}</>,
    });
  }
  rows.push({ key: "actual", label: "Actual margin", start: 0, end: bridge.actual_margin, color: "var(--total)", value: money(bridge.actual_margin), strong: true,
    tip: <><b>Actual margin</b>{money(bridge.actual_margin)}{share(bridge.actual_margin)}</> });
  return (
    <>
      <Legend items={BRIDGE_LEGEND} />
      <BarRows rows={rows} />
    </>
  );
}

// ---------- overview ----------

type Summary = {
  quotes: number; won: number; lost: number; no_bid: number; first_date: string; last_date: string; hit_rate: number;
  jobs: number; revenue: number; quoted_margin_pct: number; actual_margin_pct: number; on_time: number; hours_ratio: number;
};
type Accuracy = {
  by_work_center: { code: string; name: string; ops: number; est_hours: number; act_hours: number; setup_ratio: number | null; run_ratio: number | null; ratio: number; cost_impact: number }[];
  by_family: { name: string; jobs: number; est_hours: number; act_hours: number; ratio: number }[];
};
type Customer = {
  id: number; name: string; source_inspection: number; jobs: number; revenue: number; quoted_margin_pct: number; actual_margin_pct: number;
  actual_margin: number; cost_to_serve: number; overhead_hours: number; avg_lot: number; on_time: number; cumulative_share: number; hit_rate: number | null;
};

export function Overview() {
  const s = useApi<{ summary: Summary; bridge: Bridge }>("/summary");
  const acc = useApi<Accuracy>("/estimate-accuracy");
  const cust = useApi<Customer[]>("/customers");
  if (!s.data || !acc.data || !cust.data) return <Loading error={s.error || acc.error || cust.error} />;
  const { summary: m, bridge } = s.data;
  const worst = acc.data.by_work_center[0];
  const losing = cust.data.filter((c) => c.actual_margin < 0);
  const peak = Math.max(...cust.data.map((c) => c.cumulative_share));
  const biggest = [...bridge.steps].sort((a, b) => a.amount - b.amount)[0];
  return (
    <Page title="Overview" intro={`${m.quotes} quotes and ${m.jobs} linked jobs from ${m.first_date} to ${m.last_date}. Every job is compared with the quote it came from.`}>
      <div className="tiles">
        <Tile k="Quoted margin" v={pct(m.quoted_margin_pct, 1)} d="What the quotes assumed" />
        <Tile k="Actual margin" v={pct(m.actual_margin_pct, 1)} d={`${((m.quoted_margin_pct - m.actual_margin_pct) * 100).toFixed(1)} points below quoted`} />
        <Tile k="Hit rate" v={pct(m.hit_rate)} d={`${m.won} won · ${m.lost} lost · ${m.no_bid} no-bid`} />
        <Tile k="Actual ÷ quoted hours" v={times(m.hours_ratio)} d="1.00× means on estimate" />
        <Tile k="Shipped on time" v={pct(m.on_time)} d={`${money(m.revenue)} invoiced`} />
      </div>
      <div className="cols">
        <div className="card">
          <h2>Where the quoted margin went</h2>
          <p className="sub">All linked jobs. Each bar starts where the one above it ended.</p>
          <BridgeChart bridge={bridge} />
        </div>
        <div className="card">
          <h2>What the data says</h2>
          <p className="sub">Worked out from the numbers on the other pages.</p>
          <ol className="findings">
            <li><span className="n">1</span><span>
              <b>{worst.name}</b> takes {times(worst.ratio)} its estimated hours, the largest overrun of any work center. <a href="#/estimates">Estimate accuracy</a>
            </span></li>
            <li><span className="n">2</span><span>
              The biggest loss of margin is <b>{biggest.label.toLowerCase()}</b>: {money(-biggest.amount)} across all jobs.
            </span></li>
            <li><span className="n">3</span><span>
              <b>{losing.length} of {cust.data.length} customers</b> lose money after true costs{losing.length ? ` (${losing.map((c) => c.name).join(", ")})` : ""}. <a href="#/customers">Customers</a>
            </span></li>
            <li><span className="n">4</span><span>
              The best customers alone would earn <b>{pct(peak)}</b> of today's profit. The rest give some of it back. <a href="#/customers">Whale curve</a>
            </span></li>
            <li><span className="n">5</span><span>
              New estimates can be priced with these corrections built in. <a href="#/pricing">Price a quote</a>
            </span></li>
          </ol>
        </div>
      </div>
    </Page>
  );
}

// ---------- estimate accuracy ----------

function ratioRows(items: { key: string; label: string; ratio: number; extra: ReactNode }[]): BarRow[] {
  return items.map((i) => ({
    key: i.key, label: i.label, start: 1, end: i.ratio, color: i.ratio >= 1 ? "var(--s2)" : "var(--s1)", value: times(i.ratio),
    tip: <><b>{i.label}</b>{times(i.ratio)} · {overUnder(i.ratio)}<br />{i.extra}</>,
  }));
}

const RATIO_LEGEND = [{ label: "Ran over the estimate", color: "var(--s2)" }, { label: "Ran under the estimate", color: "var(--s1)" }];

export function Estimates() {
  const { data, error } = useApi<Accuracy>("/estimate-accuracy");
  if (!data) return <Loading error={error} />;
  return (
    <Page title="Estimate accuracy" intro="Actual hours divided by quoted hours. These ratios are the correction factors the pricing page applies to new estimates. Operations nobody clocked are left out.">
      <div className="card">
        <h2>By work center</h2>
        <p className="sub">Bars start at 1.00×, which means the job took exactly the hours quoted.</p>
        <Legend items={RATIO_LEGEND} />
        <BarRows baseline={1} baselineNote="The vertical line marks 1.00×, on estimate."
          rows={ratioRows(data.by_work_center.map((w) => ({ key: w.code, label: w.name, ratio: w.ratio,
            extra: <>{hours(w.act_hours)} h clocked vs {hours(w.est_hours)} h quoted<br />Cost at quoting rates: {signedMoney(w.cost_impact)}</> })))} />
        <div className="table-wrap" style={{ marginTop: 16 }}>
          <table>
            <thead><tr><th>Work center</th><th className="r">Operations</th><th className="r">Quoted h</th><th className="r">Actual h</th><th className="r">Setup</th><th className="r">Run</th><th className="r">Overall</th><th className="r">Cost of the gap</th></tr></thead>
            <tbody>
              {data.by_work_center.map((w) => (
                <tr key={w.code}>
                  <td>{w.name}</td><td className="r">{w.ops}</td><td className="r">{hours(w.est_hours)}</td><td className="r">{hours(w.act_hours)}</td>
                  <td className="r">{times(w.setup_ratio)}</td><td className="r">{times(w.run_ratio)}</td><td className="r"><b>{times(w.ratio)}</b></td>
                  <td className="r">{signedMoney(w.cost_impact)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="card">
        <h2>By part family</h2>
        <p className="sub">The same ratio for all direct operations on each kind of part.</p>
        <BarRows baseline={1} baselineNote="The vertical line marks 1.00×, on estimate."
          rows={ratioRows(data.by_family.map((f) => ({ key: f.name, label: f.name, ratio: f.ratio,
            extra: <>{f.jobs} jobs · {hours(f.act_hours)} h clocked vs {hours(f.est_hours)} h quoted</> })))} />
      </div>
    </Page>
  );
}

// ---------- customers ----------

export function Customers() {
  const { data, error } = useApi<Customer[]>("/customers");
  if (!data) return <Loading error={error} />;
  return (
    <Page title="Customers" intro="Profit by customer after true costs, including the overhead operations each customer needs: stock pulls, source inspection, first articles and paperwork.">
      <div className="card">
        <h2>The whale curve</h2>
        <p className="sub">Running share of total profit as customers are added, most profitable first. Where the line climbs above 100%, the customers after the peak are giving profit back.</p>
        <WhaleChart points={data.map((c) => ({ name: c.name, share: c.cumulative_share, margin: money(c.actual_margin) }))} />
      </div>
      <div className="card">
        <h2>Profit and cost to serve</h2>
        <p className="sub">In the same order as the chart. Cost to serve is the labor and burden of overhead operations, which are clocked on jobs and never quoted.</p>
        <div className="table-wrap">
          <table>
            <thead><tr><th className="r">#</th><th>Customer</th><th className="r">Jobs</th><th className="r">Revenue</th><th className="r">Quoted</th><th className="r">Actual</th><th className="r">Profit</th><th className="r">Cost to serve</th><th className="r">Avg lot</th><th className="r">Hit rate</th><th>Source insp.</th></tr></thead>
            <tbody>
              {data.map((c, i) => (
                <tr key={c.id}>
                  <td className="r">{i + 1}</td><td>{c.name}</td><td className="r">{c.jobs}</td><td className="r">{money(c.revenue)}</td>
                  <td className="r">{pct(c.quoted_margin_pct, 1)}</td>
                  <td className={`r${c.actual_margin < 0 ? " neg" : ""}`}>{pct(c.actual_margin_pct, 1)}</td>
                  <td className={`r${c.actual_margin < 0 ? " neg" : ""}`}>{money(c.actual_margin)}</td>
                  <td className="r">{money(c.cost_to_serve)}</td><td className="r">{Math.round(c.avg_lot)}</td><td className="r">{pct(c.hit_rate)}</td>
                  <td>{c.source_inspection ? "Every lot" : "No"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </Page>
  );
}

// ---------- part families ----------

type Family = { id: number; name: string; jobs: number; revenue: number; quoted_margin_pct: number; actual_margin_pct: number; actual_margin: number; contribution: number; bottleneck_hours: number; per_bottleneck_hour: number | null; scrap: number };

export function Families() {
  const { data, error } = useApi<Family[]>("/families");
  if (!data) return <Loading error={error} />;
  const onBottleneck = data.filter((f) => f.per_bottleneck_hour != null).sort((a, b) => b.per_bottleneck_hour! - a.per_bottleneck_hour!);
  return (
    <Page title="Part families" intro="Which kinds of work pay, and how much each earns per hour on the 5-axis mill, the machine that limits the shop's output.">
      <div className="card">
        <h2>Contribution per 5-axis hour</h2>
        <p className="sub">Price minus material and outside processing, divided by hours clocked on the 5-axis mill. Families that never use it are not shown.</p>
        <BarRows rows={onBottleneck.map((f) => ({
          key: f.name, label: f.name, start: 0, end: f.per_bottleneck_hour!, color: "var(--s1)", value: `${money(f.per_bottleneck_hour)}/h`,
          tip: <><b>{f.name}</b>{money(f.contribution)} contribution over {hours(f.bottleneck_hours)} h<br />{f.jobs} jobs · actual margin {pct(f.actual_margin_pct, 1)}</>,
        }))} />
      </div>
      <div className="card">
        <h2>Margin by part family</h2>
        <p className="sub">Quoted margin next to what the jobs actually earned.</p>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Part family</th><th className="r">Jobs</th><th className="r">Revenue</th><th className="r">Quoted</th><th className="r">Actual</th><th className="r">Profit</th><th className="r">Scrap</th><th className="r">5-axis hours</th></tr></thead>
            <tbody>
              {data.map((f) => (
                <tr key={f.id}>
                  <td>{f.name}</td><td className="r">{f.jobs}</td><td className="r">{money(f.revenue)}</td><td className="r">{pct(f.quoted_margin_pct, 1)}</td>
                  <td className={`r${f.actual_margin < 0 ? " neg" : ""}`}>{pct(f.actual_margin_pct, 1)}</td>
                  <td className={`r${f.actual_margin < 0 ? " neg" : ""}`}>{money(f.actual_margin)}</td>
                  <td className="r">{money(f.scrap)}</td><td className="r">{f.bottleneck_hours > 1 ? hours(f.bottleneck_hours) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </Page>
  );
}

// ---------- jobs ----------

type JobRow = { job_id: number; number: string; customer: string; family: string; part_no: string; qty: number; price: number; quoted_margin: number; actual_margin: number; erosion: number };
type JobDetail = Bridge & { number: string; customer: string; family: string; part_no: string; qty: number; ops: { seq: number; code: string; name: string; is_overhead: number; est_hours: number; act_hours: number }[] };

export function Jobs() {
  const list = useApi<JobRow[]>("/jobs");
  const [sel, setSel] = useState<number | null>(null);
  useEffect(() => {
    if (sel == null && list.data?.length) setSel(list.data[0].job_id);
  }, [list.data, sel]);
  if (!list.data) return <Loading error={list.error} />;
  return (
    <Page title="Jobs" intro="The 60 jobs that lost the most margin between quote and invoice. Pick one to see where its margin went.">
      <div className="cols">
        <div className="card">
          <h2>Largest margin losses</h2>
          <p className="sub">Sorted by dollars lost against the quote.</p>
          <div className="table-wrap" style={{ maxHeight: 560, overflowY: "auto" }}>
            <table>
              <thead><tr><th>Job</th><th>Customer</th><th className="r">Quoted margin</th><th className="r">Actual margin</th></tr></thead>
              <tbody>
                {list.data.map((j) => (
                  <tr key={j.job_id} className={`click${sel === j.job_id ? " sel" : ""}`} onClick={() => setSel(j.job_id)} tabIndex={0}
                    onKeyDown={(e) => e.key === "Enter" && setSel(j.job_id)}>
                    <td>{j.number}</td><td>{j.customer}</td><td className="r">{money(j.quoted_margin)}</td>
                    <td className={`r${j.actual_margin < 0 ? " neg" : ""}`}>{money(j.actual_margin)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        {sel != null && <JobCard key={sel} id={sel} />}
      </div>
    </Page>
  );
}

function JobCard({ id }: { id: number }) {
  const { data, error } = useApi<JobDetail>(`/jobs/${id}`);
  if (!data) return <div className="card"><Loading error={error} /></div>;
  return (
    <div className="card">
      <h2>{data.number} · {data.part_no}</h2>
      <p className="sub">{data.customer} · {data.family} · {data.qty} pieces · {money(data.revenue)}</p>
      <BridgeChart bridge={data} />
      <div className="table-wrap" style={{ marginTop: 16 }}>
        <table className="wrap-first">
          <thead><tr><th>Operation</th><th className="r">Quoted h</th><th className="r">Actual h</th><th className="r">Ratio</th></tr></thead>
          <tbody>
            {data.ops.map((o) => (
              <tr key={o.seq}>
                <td>{o.seq} · {o.name}{o.is_overhead ? <span className="muted"> (overhead)</span> : null}</td>
                <td className="r">{o.is_overhead ? "–" : hours(o.est_hours)}</td>
                <td className="r">{o.act_hours === 0 && !o.is_overhead ? <span className="pill warn">! Not clocked</span> : hours(o.act_hours)}</td>
                <td className="r">{o.is_overhead || o.act_hours === 0 ? "–" : times(o.act_hours / o.est_hours)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------- data checks ----------

type Check = { title: string; why: string; failing: number; total: number; share: number; status: "pass" | "warn" | "fail" };

const STATUS = {
  pass: { cls: "good", text: "✓ Pass" },
  warn: { cls: "warn", text: "! Warning" },
  fail: { cls: "crit", text: "✕ Fail" },
};

export function DataChecks() {
  const { data, error } = useApi<Check[]>("/data-checks");
  if (!data) return <Loading error={error} />;
  return (
    <Page title="Data checks" intro="Every number in this app depends on how well the shop records its work. These checks show where the records fall short, and what each gap does to the analysis.">
      <div className="card">
        {data.map((c) => (
          <div className="check" key={c.title}>
            <span><span className={`pill ${STATUS[c.status].cls}`}>{STATUS[c.status].text}</span></span>
            <div>
              <h3>{c.title}</h3>
              <p>{c.why}</p>
            </div>
            <div className="num" style={{ textAlign: "right" }}>
              <b>{c.failing.toLocaleString()}</b> of {c.total.toLocaleString()}
              <div className="muted">{pct(c.share, 1)} fail</div>
            </div>
          </div>
        ))}
      </div>
    </Page>
  );
}
