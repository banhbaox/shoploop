-- ShopLoop schema. All data in this project is synthetic.

CREATE TABLE users (
  id            INTEGER PRIMARY KEY,
  email         TEXT NOT NULL UNIQUE,
  name          TEXT NOT NULL,
  role          TEXT NOT NULL CHECK (role IN ('estimator', 'manager')),
  password_hash TEXT NOT NULL
);

CREATE TABLE customers (
  id                INTEGER PRIMARY KEY,
  name              TEXT NOT NULL UNIQUE,
  source_inspection INTEGER NOT NULL DEFAULT 0,  -- customer inspects every lot on site
  terms_days        INTEGER NOT NULL DEFAULT 30
);

CREATE TABLE part_families (
  id   INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE
);

CREATE TABLE work_centers (
  id            INTEGER PRIMARY KEY,
  code          TEXT NOT NULL UNIQUE,
  name          TEXT NOT NULL,
  labor_rate    REAL NOT NULL,              -- $/hr
  flat_burden   REAL NOT NULL,              -- shop-wide overhead rate used when quoting
  true_burden   REAL NOT NULL,              -- overhead this work center actually drives
  is_bottleneck INTEGER NOT NULL DEFAULT 0,
  is_overhead   INTEGER NOT NULL DEFAULT 0  -- clocked for the record, never quoted
);

CREATE TABLE quotes (
  id            INTEGER PRIMARY KEY,
  number        TEXT NOT NULL UNIQUE,
  customer_id   INTEGER NOT NULL REFERENCES customers(id),
  family_id     INTEGER NOT NULL REFERENCES part_families(id),
  part_no       TEXT NOT NULL,
  qty           INTEGER NOT NULL CHECK (qty > 0),
  quoted_price  REAL NOT NULL,
  est_material  REAL NOT NULL DEFAULT 0,
  est_osp       REAL NOT NULL DEFAULT 0,    -- outside processing
  quote_date    TEXT NOT NULL,
  lead_days     INTEGER NOT NULL DEFAULT 30,
  estimator     TEXT NOT NULL,
  outcome       TEXT NOT NULL DEFAULT 'open' CHECK (outcome IN ('open', 'won', 'lost', 'no_bid')),
  lost_reason   TEXT,
  approval      TEXT NOT NULL DEFAULT 'approved' CHECK (approval IN ('requested', 'approved', 'rejected')),
  approval_note TEXT,
  decided_by    INTEGER REFERENCES users(id),
  created_by    INTEGER REFERENCES users(id)
);

CREATE TABLE quote_ops (
  id             INTEGER PRIMARY KEY,
  quote_id       INTEGER NOT NULL REFERENCES quotes(id) ON DELETE CASCADE,
  seq            INTEGER NOT NULL,
  work_center_id INTEGER NOT NULL REFERENCES work_centers(id),
  est_setup_hrs  REAL NOT NULL DEFAULT 0,
  est_run_hrs    REAL NOT NULL DEFAULT 0
);

CREATE TABLE jobs (
  id              INTEGER PRIMARY KEY,
  number          TEXT NOT NULL UNIQUE,
  quote_id        INTEGER REFERENCES quotes(id),  -- NULL = job was never linked to its quote
  customer_id     INTEGER NOT NULL REFERENCES customers(id),
  actual_material REAL NOT NULL DEFAULT 0,
  actual_osp      REAL NOT NULL DEFAULT 0,
  scrap_cost      REAL NOT NULL DEFAULT 0,
  invoiced        REAL NOT NULL DEFAULT 0,
  promised_date   TEXT NOT NULL,
  ship_date       TEXT NOT NULL
);

-- The job routing: each operation carries the estimate it was planned with
-- and the hours actually clocked against it.
CREATE TABLE job_ops (
  id             INTEGER PRIMARY KEY,
  job_id         INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  seq            INTEGER NOT NULL,
  work_center_id INTEGER NOT NULL REFERENCES work_centers(id),
  est_setup_hrs  REAL NOT NULL DEFAULT 0,
  est_run_hrs    REAL NOT NULL DEFAULT 0,
  act_setup_hrs  REAL NOT NULL DEFAULT 0,
  act_run_hrs    REAL NOT NULL DEFAULT 0
);

CREATE INDEX idx_quotes_customer ON quotes(customer_id);
CREATE INDEX idx_quote_ops_quote ON quote_ops(quote_id);
CREATE INDEX idx_jobs_quote ON jobs(quote_id);
CREATE INDEX idx_job_ops_job ON job_ops(job_id);

-- Standard cost of a quote: what the estimate says it costs, at the flat burden rate.
CREATE VIEW v_quote_cost AS
SELECT q.id AS quote_id,
       COALESCE(SUM(o.est_setup_hrs + o.est_run_hrs), 0) AS est_hours,
       q.est_material + q.est_osp
         + COALESCE(SUM((o.est_setup_hrs + o.est_run_hrs) * (w.labor_rate + w.flat_burden)), 0) AS std_cost
FROM quotes q
LEFT JOIN quote_ops o ON o.quote_id = q.id
LEFT JOIN work_centers w ON w.id = o.work_center_id
GROUP BY q.id;

-- Margin bridge per job: quoted margin, and each reason the actual margin differs.
-- quoted_margin - (the six variance columns) = actual_margin.
CREATE VIEW v_job_bridge AS
SELECT j.id AS job_id,
       j.number,
       q.id AS quote_id,
       q.customer_id,
       q.family_id,
       q.part_no,
       q.qty,
       q.quoted_price AS price,
       q.est_material + q.est_osp + SUM(CASE WHEN w.is_overhead = 0
            THEN (o.est_setup_hrs + o.est_run_hrs) * (w.labor_rate + w.flat_burden) ELSE 0 END) AS quoted_cost,
       SUM(CASE WHEN w.is_overhead = 0
            THEN ((o.act_setup_hrs + o.act_run_hrs) - (o.est_setup_hrs + o.est_run_hrs)) * (w.labor_rate + w.flat_burden)
            ELSE 0 END) AS labor_var,
       SUM(CASE WHEN w.is_overhead = 0
            THEN (o.act_setup_hrs + o.act_run_hrs) * (w.true_burden - w.flat_burden) ELSE 0 END) AS burden_trueup,
       SUM(CASE WHEN w.is_overhead = 1
            THEN (o.act_setup_hrs + o.act_run_hrs) * (w.labor_rate + w.true_burden) ELSE 0 END) AS overhead_ops,
       SUM(CASE WHEN w.is_overhead = 1 THEN o.act_setup_hrs + o.act_run_hrs ELSE 0 END) AS overhead_hours,
       SUM(CASE WHEN w.is_bottleneck = 1 THEN o.act_setup_hrs + o.act_run_hrs ELSE 0 END) AS bottleneck_hours,
       j.actual_material - q.est_material AS material_var,
       j.actual_osp - q.est_osp AS osp_var,
       j.scrap_cost AS scrap,
       j.actual_material,
       j.actual_osp,
       j.promised_date,
       j.ship_date
FROM jobs j
JOIN quotes q ON q.id = j.quote_id
JOIN job_ops o ON o.job_id = j.id
JOIN work_centers w ON w.id = o.work_center_id
GROUP BY j.id;
