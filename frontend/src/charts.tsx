import { useState, type ReactNode } from "react";
import { pct } from "./format";

// ---------- tooltip ----------

type Tip = { x: number; y: number; node: ReactNode };

/** A tooltip that follows the pointer. `bind(content)` gives the handlers for a mark. */
export function useTip() {
  const [tip, setTip] = useState<Tip | null>(null);
  const bind = (node: ReactNode) => ({
    onMouseMove: (e: React.MouseEvent) => setTip({ x: e.clientX, y: e.clientY, node }),
    onMouseLeave: () => setTip(null),
  });
  const flip = tip && tip.x > window.innerWidth - 300;
  const el = tip ? (
    <div className="tip" style={{ top: tip.y + 14, ...(flip ? { right: window.innerWidth - tip.x + 14 } : { left: tip.x + 14 }) }}>
      {tip.node}
    </div>
  ) : null;
  return { bind, el };
}

export function Legend({ items }: { items: { label: string; color: string; line?: boolean }[] }) {
  return (
    <div className="legend">
      {items.map((i) => (
        <span key={i.label}>
          <i className={i.line ? "line" : ""} style={{ background: i.color }} />
          {i.label}
        </span>
      ))}
    </div>
  );
}

// ---------- horizontal bars on one shared scale ----------

export type BarRow = {
  key: string;
  label: string;
  /** The bar spans start..end on the value scale. */
  start: number;
  end: number;
  color: string;
  value: string;
  tip: ReactNode;
  strong?: boolean;
};

/**
 * Rows of horizontal bars. Used for waterfalls (each bar starts where the last
 * ended), for ratios around a baseline of 1.0, and for plain ranked bars.
 */
export function BarRows({ rows, baseline = 0, baselineNote }: { rows: BarRow[]; baseline?: number; baselineNote?: string }) {
  const { bind, el } = useTip();
  const values = rows.flatMap((r) => [r.start, r.end]).concat(baseline);
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo || 1;
  const pos = (v: number) => ((v - lo) / span) * 100;
  return (
    <div>
      <div className="rows">
        {rows.map((r) => {
          const a = Math.min(r.start, r.end);
          const b = Math.max(r.start, r.end);
          return (
            <div key={r.key} className={`row${r.strong ? " strong" : ""}`} {...bind(r.tip)}>
              <div className="lab" title={r.label}>{r.label}</div>
              <div className="track">
                <div className="base" style={{ left: `${pos(baseline)}%` }} />
                <div className="bar" style={{ left: `${pos(a)}%`, width: `${pos(b) - pos(a)}%`, background: r.color }} />
              </div>
              <div className="val">{r.value}</div>
            </div>
          );
        })}
      </div>
      {baselineNote && <p className="base-note">{baselineNote}</p>}
      {el}
    </div>
  );
}

// ---------- whale curve ----------

export type WhalePoint = { name: string; share: number; margin: string };

/** Running share of total profit as customers are added, best first. */
export function WhaleChart({ points }: { points: WhalePoint[] }) {
  const { bind, el } = useTip();
  const [hover, setHover] = useState<number | null>(null);
  const W = 720, H = 300, L = 48, R = 24, T = 26, B = 40;
  const n = points.length;
  const peak = points.reduce((best, p, i) => (p.share > points[best].share ? i : best), 0);
  const yMax = Math.max(1.1, points[peak].share + 0.08);
  const yMin = Math.min(0, ...points.map((p) => p.share));
  const x = (i: number) => L + ((W - L - R) * i) / n; // i = 0 is the origin, before any customer
  const y = (v: number) => T + ((H - T - B) * (yMax - v)) / (yMax - yMin);
  const path = "M" + [[x(0), y(0)], ...points.map((p, i) => [x(i + 1), y(p.share)])].map((p) => p.join(",")).join(" L");
  const slot = (W - L - R) / n;
  return (
    <div>
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Running share of total profit by customer, best first">
        {[0, 0.5].map((t) => (
          <g key={t}>
            <line className="grid" x1={L} x2={W - R} y1={y(t)} y2={y(t)} />
            <text x={L - 8} y={y(t) + 4} textAnchor="end">{pct(t)}</text>
          </g>
        ))}
        <line className="ref" x1={L} x2={W - R} y1={y(1)} y2={y(1)} />
        <text x={L - 8} y={y(1) + 4} textAnchor="end">100%</text>
        <text x={W - R} y={y(1) + 16} textAnchor="end">Total profit today</text>
        <path d={path} fill="none" stroke="var(--s1)" strokeWidth={2} strokeLinejoin="round" />
        {hover != null && <line className="grid" x1={x(hover + 1)} x2={x(hover + 1)} y1={T} y2={H - B} />}
        {points.map((p, i) => (
          <g key={p.name}>
            <circle cx={x(i + 1)} cy={y(p.share)} r={hover === i ? 6 : 4.5} fill="var(--s1)" stroke="var(--surface)" strokeWidth={2} />
            <text x={x(i + 1)} y={H - B + 18} textAnchor="middle">{i + 1}</text>
          </g>
        ))}
        <text className="strong-text" x={x(peak + 1)} y={y(points[peak].share) - 12} textAnchor="middle">
          Peak {pct(points[peak].share)}
        </text>
        <text x={(L + W - R) / 2} y={H - 4} textAnchor="middle">Customers, most profitable first</text>
        {points.map((p, i) => {
          const handlers = bind(
            <>
              <b>{i + 1}. {p.name}</b>
              Profit from this customer: {p.margin}
              <br />
              Running total: {pct(p.share)} of today's profit
            </>,
          );
          return (
            <rect
              key={p.name}
              x={x(i + 1) - slot / 2}
              y={T}
              width={slot}
              height={H - T - B}
              fill="transparent"
              onMouseMove={(e) => { setHover(i); handlers.onMouseMove(e); }}
              onMouseLeave={() => { setHover(null); handlers.onMouseLeave(); }}
            />
          );
        })}
      </svg>
      {el}
    </div>
  );
}

// ---------- hit rate by price level ----------

export type HitBucket = { label: string; quotes: number; hit_rate: number | null; fitted: number };

export function HitRateChart({ buckets }: { buckets: HitBucket[] }) {
  const { bind, el } = useTip();
  const W = 720, H = 280, L = 48, R = 16, T = 16, B = 44;
  const slot = (W - L - R) / buckets.length;
  const barW = Math.min(64, slot - 24);
  const cx = (i: number) => L + slot * (i + 0.5);
  const y = (v: number) => T + (H - T - B) * (1 - v);
  const line = "M" + buckets.map((b, i) => `${cx(i)},${y(b.fitted)}`).join(" L");
  return (
    <div>
      <Legend items={[{ label: "Quotes won (observed)", color: "var(--s1)" }, { label: "Fitted win curve", color: "var(--s2)", line: true }]} />
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Share of quotes won at each price level">
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <g key={t}>
            <line className="grid" x1={L} x2={W - R} y1={y(t)} y2={y(t)} />
            <text x={L - 8} y={y(t) + 4} textAnchor="end">{pct(t)}</text>
          </g>
        ))}
        {buckets.map((b, i) => {
          const h = b.hit_rate == null ? 0 : y(0) - y(b.hit_rate);
          return (
            <g key={b.label}>
              {b.hit_rate != null && (
                <path
                  d={`M${cx(i) - barW / 2},${y(0)} v${-Math.max(h - 4, 0)} q0,-4 4,-4 h${barW - 8} q4,0 4,4 v${Math.max(h - 4, 0)} z`}
                  fill="var(--s1)"
                />
              )}
              <text x={cx(i)} y={H - B + 18} textAnchor="middle">{b.label}</text>
            </g>
          );
        })}
        <path d={line} fill="none" stroke="var(--s2)" strokeWidth={2} strokeLinejoin="round" />
        {buckets.map((b, i) => (
          <circle key={b.label} cx={cx(i)} cy={y(b.fitted)} r={4.5} fill="var(--s2)" stroke="var(--surface)" strokeWidth={2} />
        ))}
        <text x={(L + W - R) / 2} y={H - 4} textAnchor="middle">Quoted price ÷ standard cost</text>
        {buckets.map((b, i) => (
          <rect
            key={b.label}
            x={L + slot * i}
            y={T}
            width={slot}
            height={H - T - B}
            fill="transparent"
            {...bind(
              <>
                <b>Priced at {b.label}× standard cost</b>
                {b.quotes} quotes · won {pct(b.hit_rate)}
                <br />
                Fitted curve: {pct(b.fitted)}
              </>,
            )}
          />
        ))}
      </svg>
      {el}
    </div>
  );
}
