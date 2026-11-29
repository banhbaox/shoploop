const usd0 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

/** $12,345. Negative amounts use a real minus sign. */
export function money(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "–";
  const s = usd0.format(Math.abs(n));
  return Math.round(n) < 0 ? `−${s}` : s;
}

/** +$1,200 or −$1,200: for changes, where the sign is the point. */
export function signedMoney(n: number): string {
  return Math.round(n) > 0 ? `+${money(n)}` : money(n);
}

/** 0.224 -> "22%". */
export function pct(x: number | null | undefined, digits = 0): string {
  if (x == null || !Number.isFinite(x)) return "–";
  const v = (x * 100).toFixed(digits);
  return `${v.startsWith("-") ? "−" + v.slice(1) : v}%`;
}

/** 1.3 -> "1.30×": actual hours as a multiple of estimated hours. */
export function times(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return "–";
  return `${x.toFixed(2)}×`;
}

export function hours(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return "–";
  return x.toLocaleString("en-US", { maximumFractionDigits: x < 100 ? 1 : 0 });
}

/** "30% over" / "10% under" / "on estimate" for an actual-to-estimate ratio. */
export function overUnder(ratio: number): string {
  const d = Math.round((ratio - 1) * 100);
  if (d === 0) return "on estimate";
  return d > 0 ? `${d}% over` : `${-d}% under`;
}
