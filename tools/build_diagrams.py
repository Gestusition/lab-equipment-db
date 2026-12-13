"""Builds output/diagrams.html: every diagram of the project in one page.

  * EER v2 (overview + six module pages) from docs/eer/build_eer.py
    (this also refreshes docs/EER_v2.html; no PDF is produced)
  * Relational schema diagrams, one per PostgreSQL schema, read from the
    LIVE database catalog: tables, columns, PK / FK / UNIQUE, foreign-key
    lines, row counts, trigger counts; report views with the tables they read
  * Read-only table, partition and view data with client-side filtering
  * Every trigger (table, timing and events, condition, function)
  * The test results stored in test.result

Everything is regenerated on every run, so the page always matches the code.

    python tools/build_diagrams.py --psql <psql.exe> --port 5433 --db labdb --out output
"""
import argparse
import base64
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "docs", "eer"))
import build_eer  # noqa: E402

SCHEMA_ORDER = ["public", "org", "inventory", "training", "booking", "service", "finance", "audit", "report"]
SCHEMA_COLOR = {"org": "#3b6fd8", "inventory": "#2e9d4f", "training": "#d68a00", "booking": "#c2407e",
                "service": "#6f55d9", "finance": "#14968a", "audit": "#6b7280", "report": "#b45309",
                "public": "#475569"}
SCHEMA_TITLE = {"public": "Shared types and helpers", "org": "Organisation, people and projects",
                "inventory": "Categories, equipment, components, transfers, consumables",
                "training": "Courses, sessions and authorization", "booking": "Reservations, waitlist and usage",
                "service": "Incidents, maintenance and calibration", "finance": "Ownership, grants, rates and charges",
                "audit": "Change log, history protection", "report": "Reporting views"}
EDGE_COLORS = ["#2563eb", "#dc2626", "#059669", "#d97706", "#7c3aed", "#db2777", "#0891b2", "#65a30d",
               "#9333ea", "#ea580c", "#0d9488", "#4f46e5"]

MONO = "Consolas, 'Cascadia Mono', Menlo, monospace"
SANS = "Inter, 'Segoe UI', Helvetica, Arial, sans-serif"
CH = 7.1          # width of one monospace character at 12px
ROW, HEAD, PAD = 19, 30, 10
COL_GAP, BOX_GAP = 150, 34

CATALOG_SQL = r"""
WITH s AS (
  SELECT oid, nspname FROM pg_namespace
  WHERE nspname NOT IN ('pg_catalog','information_schema','pg_toast','test') AND nspname NOT LIKE 'pg\_%'
), rel AS (
  SELECT c.oid, s.nspname AS schema, c.relname AS name, c.relkind::text AS kind,
         obj_description(c.oid,'pg_class') AS comment, c.relkind = 'p' AS partitioned
  FROM pg_class c JOIN s ON s.oid = c.relnamespace
  WHERE c.relkind IN ('r','p','v','m') AND NOT c.relispartition
    AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.deptype='e')
)
SELECT json_build_object(
 'tables', (SELECT coalesce(json_agg(json_build_object(
     'schema', schema, 'name', name, 'kind', kind, 'comment', comment, 'partitioned', partitioned,
     'rows', CASE WHEN kind IN ('r','p','m') THEN (xpath('/row/c/text()',
              query_to_xml(format('SELECT count(*) AS c FROM %I.%I', schema, name), false, true, '')))[1]::text::bigint END,
     'uses', (SELECT json_agg(DISTINCT u.table_schema || '.' || u.table_name)
              FROM information_schema.view_table_usage u
              WHERE u.view_schema = rel.schema AND u.view_name = rel.name),
     'columns', (SELECT json_agg(json_build_object(
          'name', a.attname, 'type', format_type(a.atttypid, a.atttypmod), 'notnull', a.attnotnull,
          'pk', EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid=rel.oid AND k.contype='p' AND a.attnum = ANY(k.conkey)),
          'uq', EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid=rel.oid AND k.contype='u' AND a.attnum = ANY(k.conkey)),
          'fk', EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid=rel.oid AND k.contype='f' AND a.attnum = ANY(k.conkey)))
          ORDER BY a.attnum)
        FROM pg_attribute a WHERE a.attrelid = rel.oid AND a.attnum > 0 AND NOT a.attisdropped)
   ) ORDER BY schema, name), '[]'::json) FROM rel),
 'fks', (SELECT coalesce(json_agg(json_build_object(
     'name', k.conname, 'src_schema', sn.nspname, 'src', sc.relname, 'tgt_schema', tn.nspname, 'tgt', tc.relname,
     'src_cols', (SELECT json_agg(a.attname ORDER BY x.i) FROM unnest(k.conkey) WITH ORDINALITY x(n,i)
                  JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = x.n),
     'tgt_cols', (SELECT json_agg(a.attname ORDER BY x.i) FROM unnest(k.confkey) WITH ORDINALITY x(n,i)
                  JOIN pg_attribute a ON a.attrelid = k.confrelid AND a.attnum = x.n),
     'def', pg_get_constraintdef(k.oid)) ORDER BY k.conname), '[]'::json)
   FROM pg_constraint k
   JOIN pg_class sc ON sc.oid = k.conrelid JOIN pg_namespace sn ON sn.oid = sc.relnamespace
   JOIN pg_class tc ON tc.oid = k.confrelid JOIN pg_namespace tn ON tn.oid = tc.relnamespace
   WHERE k.contype = 'f' AND k.conparentid = 0 AND NOT sc.relispartition
     AND sn.nspname IN (SELECT nspname FROM s)),
 'triggers', (SELECT coalesce(json_agg(json_build_object(
     'schema', n.nspname, 'table', c.relname, 'name', t.tgname, 'def', pg_get_triggerdef(t.oid),
     'function', t.tgfoid::regproc::text, 'enabled', t.tgenabled <> 'D')
     ORDER BY n.nspname, c.relname, t.tgname), '[]'::json)
   FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE NOT t.tgisinternal AND t.tgparentid = 0 AND NOT c.relispartition
     AND n.nspname IN (SELECT nspname FROM s)),
 'objects', (SELECT json_object_agg(nspname, json_build_object(
     'functions', (SELECT count(*) FROM pg_proc p WHERE p.pronamespace = s.oid AND p.prokind IN ('f','p')
                   AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid=p.oid AND d.deptype='e')),
     'triggers', (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
                  WHERE c.relnamespace = s.oid AND NOT t.tgisinternal AND t.tgparentid = 0),
     'indexes', (SELECT count(*) FROM pg_class c JOIN pg_index i ON i.indexrelid=c.oid
                 JOIN pg_class r ON r.oid=i.indrelid
                 WHERE c.relnamespace = s.oid AND NOT r.relispartition),
     'types', (SELECT count(*) FROM pg_type t WHERE t.typnamespace = s.oid AND t.typtype IN ('e','d','c')
               AND (t.typtype <> 'c' OR EXISTS (SELECT 1 FROM pg_class c WHERE c.oid=t.typrelid AND c.relkind='c'))
               AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid=t.oid AND d.deptype='e'))))
   FROM s),
 'server', version(),
 'database', current_database()
);
"""

TESTS_SQL = """
SELECT coalesce(json_agg(row_to_json(r) ORDER BY test_no), '[]'::json)
FROM test.result r;
"""


def psql_json(args, sql):
    env = dict(os.environ, PGCLIENTENCODING="UTF8")
    cmd = [args.psql, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-h", args.host, "-p", str(args.port),
           "-U", args.user, "-d", args.db, "-c", sql]
    r = subprocess.run(cmd, capture_output=True, env=env)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip())
    return json.loads(r.stdout.decode("utf-8"))


def data_snapshot(args, cat):
    """Read project relations in one repeatable-read transaction, including empty tables."""
    relations = [t for t in cat["tables"] if t["schema"] in SCHEMA_ORDER[1:]]
    extra = psql_json(args, """
        SELECT coalesce(json_agg(json_build_object(
            'schema', n.nspname, 'name', c.relname, 'kind', CASE WHEN c.relispartition THEN 'partition' ELSE 'r' END,
            'columns', (SELECT json_agg(json_build_object('name', a.attname,
                'type', format_type(a.atttypid,a.atttypmod),
                'pk', EXISTS(SELECT FROM pg_constraint k WHERE k.conrelid=c.oid
                             AND k.contype='p' AND a.attnum=ANY(k.conkey))) ORDER BY a.attnum)
                FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped)
        ) ORDER BY c.relname), '[]'::json)
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE (n.nspname='audit' AND c.relispartition AND c.relkind='r')
           OR (n.nspname='test' AND c.relname='result' AND c.relkind='r')
    """)
    def ident(name):
        return '"' + name.replace('"', '""') + '"'

    queries = ["BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;"]
    snapshot = []
    for t in relations + extra:
        columns = t["columns"]
        name = ident(t["schema"]) + "." + ident(t["name"])
        keys = [ident(c["name"]) for c in columns if c["pk"]]
        # PostgreSQL text output preserves numeric precision, intervals and timestamps.
        values = ", ".join(ident(c["name"]) + "::text" for c in columns)
        order = " ORDER BY " + ", ".join(keys) if keys else ""
        queries.append(f"SELECT coalesce(json_agg(r.val),'[]'::json) FROM "
                       f"(SELECT json_build_array({values}) AS val FROM {name}{order}) r;")
        snapshot.append({k: t[k] for k in ("schema", "name", "kind", "columns")})
    queries.append("COMMIT;")
    cmd = [args.psql, "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-h", args.host, "-p", str(args.port),
           "-U", args.user, "-d", args.db, "-f", "-"]
    result = subprocess.run(cmd, input="\n".join(queries).encode(), capture_output=True,
                            env=dict(os.environ, PGCLIENTENCODING="UTF8"))
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf8", "replace"))
    lines = result.stdout.splitlines()
    if len(lines) != len(snapshot):
        raise RuntimeError("Incomplete relation snapshot")
    for t, line in zip(snapshot, lines):
        t["data"] = json.loads(line)
    return snapshot


def page_asset(name):
    with open(os.path.join(ROOT, "tools", name), encoding="utf8") as f:
        return f.read()


def esc(s):
    return html.escape(str(s), quote=True)


TRIGGER_RE = re.compile(r"CREATE (?:CONSTRAINT )?TRIGGER \S+ (.*?) ON \S+ (.*?)\s*EXECUTE (?:FUNCTION|PROCEDURE) ", re.S)


def wbr(s):
    """Escapes s and lets long snake_case names wrap after underscores and dots."""
    return esc(s).replace("_", "_<wbr>").replace(".", ".<wbr>")


def trigger_parts(tr):
    """Splits pg_get_triggerdef() into (events, level, deferred, when-condition)."""
    m = TRIGGER_RE.match(tr["def"])
    if not m:
        return tr["def"], "", False, ""
    events, rest = m.group(1), m.group(2)
    level = "row" if "FOR EACH ROW" in rest else "statement"
    w = re.search(r"WHEN \((.*)\)\s*$", rest, re.S)
    return events, level, "INITIALLY DEFERRED" in rest, (w.group(1) if w else "")


def triggers_by_table(cat):
    out = {}
    for tr in cat.get("triggers") or []:
        out.setdefault((tr["schema"], tr["table"]), []).append(tr)
    return out


# ===================================================================== relational diagrams
class Box:
    def __init__(self, key, title, cols, kind, color, subtitle=""):
        self.key, self.title, self.cols, self.kind, self.color, self.subtitle = key, title, cols, kind, color, subtitle
        namew = max([len(c["name"]) for c in cols] + [4])
        typew = max([len(short_type(c["type"])) for c in cols] + [4])
        self.name_x = PAD + 26
        self.type_x = self.name_x + namew * CH + 18
        self.w = max(self.type_x + typew * CH + PAD, len(title) * 8.0 + 2 * PAD, len(subtitle) * 6.2 + 2 * PAD, 150)
        self.h = HEAD + (14 if subtitle else 0) + max(len(cols), 1) * ROW + 6
        self.x = self.y = 0

    def row_y(self, col):
        names = [c["name"] for c in self.cols]
        i = names.index(col) if col in names else 0
        return self.y + HEAD + (14 if self.subtitle else 0) + i * ROW + ROW / 2 + 3

    def svg(self):
        x, y, w = self.x, self.y, self.w
        stub = self.kind == "stub"
        fill = "#f8fafc" if stub else "#ffffff"
        dash = ' stroke-dasharray="5 4"' if stub else ""
        hh = HEAD + (14 if self.subtitle else 0)
        out = [f'<g class="tbl" data-t="{esc(self.key)}">',
               f'<rect x="{x}" y="{y}" width="{w}" height="{self.h}" rx="7" fill="{fill}" stroke="{self.color}" stroke-width="1.6"{dash}/>',
               f'<path d="M{x},{y + 7} a7,7 0 0 1 7,-7 h{w - 14} a7,7 0 0 1 7,7 v{hh - 7} h{-w} z" '
               f'fill="{self.color}" fill-opacity="{0.12 if stub else 0.9}"/>',
               f'<text x="{x + PAD}" y="{y + 20}" font-family="{SANS}" font-size="13.5" font-weight="700" '
               f'fill="{self.color if stub else "#fff"}">{esc(self.title)}</text>']
        if self.subtitle:
            out.append(f'<text x="{x + PAD}" y="{y + 36}" font-family="{SANS}" font-size="10.5" '
                       f'fill="{"#64748b" if stub else "#fff"}" fill-opacity="0.95">{esc(self.subtitle)}</text>')
        for i, c in enumerate(self.cols):
            ry = y + hh + i * ROW
            if i % 2 == 1:
                out.append(f'<rect x="{x + 1}" y="{ry}" width="{w - 2}" height="{ROW}" fill="#f1f5f9"/>')
            tag, tcol = ("PK", "#b45309") if c.get("pk") else (("FK", "#2563eb") if c.get("fk") else
                                                               (("UQ", "#7c3aed") if c.get("uq") else ("", "")))
            if tag:
                out.append(f'<text x="{x + PAD}" y="{ry + 14}" font-family="{SANS}" font-size="9.5" '
                           f'font-weight="700" fill="{tcol}">{tag}</text>')
            weight = "700" if c.get("pk") else "400"
            ul = ' text-decoration="underline"' if c.get("pk") else ""
            out.append(f'<text x="{x + self.name_x}" y="{ry + 14}" font-family="{MONO}" font-size="12" '
                       f'font-weight="{weight}" fill="#0f172a"{ul}>{esc(c["name"])}</text>')
            t = short_type(c["type"]) + ("" if c.get("notnull") or c.get("pk") else "?")
            out.append(f'<text x="{x + self.type_x}" y="{ry + 14}" font-family="{MONO}" font-size="11.5" '
                       f'fill="#64748b">{esc(t)}</text>')
        out.append("</g>")
        return "".join(out)


def short_type(t):
    t = (t.replace("timestamp with time zone", "timestamptz").replace("timestamp without time zone", "timestamp")
         .replace("character varying", "varchar").replace("double precision", "float8"))
    return t if len(t) <= 30 else t[:29] + "…"


def edge_path(a, b, sy, ty, self_loop=False):
    """a = source box, b = target box. Returns (path d, end point side)."""
    if self_loop:
        x = a.x + a.w
        return f"M{x},{sy} C{x + 70},{sy} {x + 70},{ty} {x},{ty}"
    if a.x > b.x + b.w:                       # normal: source right of target
        x1, x2 = a.x, b.x + b.w
        dx = max(50, (x1 - x2) * 0.45)
        return f"M{x1},{sy} C{x1 - dx},{sy} {x2 + dx},{ty} {x2},{ty}"
    if a.x + a.w < b.x:                       # source left of target
        x1, x2 = a.x + a.w, b.x
        dx = max(50, (x2 - x1) * 0.45)
        return f"M{x1},{sy} C{x1 + dx},{sy} {x2 - dx},{ty} {x2},{ty}"
    x1, x2 = a.x + a.w, b.x + b.w             # same column: loop round the right side
    xm = max(x1, x2) + 60 + abs(sy - ty) * 0.08
    return f"M{x1},{sy} C{xm},{sy} {xm},{ty} {x2},{ty}"


def relational_svg(schema, cat):
    color = SCHEMA_COLOR.get(schema, "#475569")
    tables = [t for t in cat["tables"] if t["schema"] == schema]
    base = [t for t in tables if t["kind"] in ("r", "p")]
    views = [t for t in tables if t["kind"] in ("v", "m")]
    fks = [f for f in cat["fks"] if f["src_schema"] == schema]
    local = {t["name"] for t in base}
    trg = triggers_by_table(cat)
    ntrg = sum(len(v) for (s, _), v in trg.items() if s == schema)

    def trg_note(name):
        n = len(trg.get((schema, name), []))
        return f" · {n} trigger{'s' if n != 1 else ''}" if n else ""

    def trg_tip(name):
        ts = trg.get((schema, name), [])
        return "triggers: " + ", ".join(f'{t["name"]} ({trigger_parts(t)[0]})' for t in ts) if ts else ""

    boxes = {}
    for t in base:
        sub = ("partitioned · " if t["partitioned"] else "") + f'{t["rows"]:,} rows' + trg_note(t["name"])
        boxes[t["name"]] = Box(f"{schema}.{t['name']}", t["name"], t["columns"], "table", color, sub)
        boxes[t["name"]].tips = [trg_tip(t["name"])]
    stubs = {}
    for f in fks:
        if f["tgt_schema"] != schema:
            k = f'{f["tgt_schema"]}.{f["tgt"]}'
            stubs.setdefault(k, [])
            for c in f["tgt_cols"]:
                if c not in stubs[k]:
                    stubs[k].append(c)
    allcols = {(t["schema"], t["name"]): {c["name"]: c for c in t["columns"]} for t in cat["tables"]}
    for k, cols in stubs.items():
        s, n = k.split(".", 1)
        info = allcols.get((s, n), {})
        boxes[k] = Box(k, k, [info.get(c, {"name": c, "type": "", "pk": True}) for c in cols], "stub",
                       SCHEMA_COLOR.get(s, "#64748b"), "other module")

    # ---- levels: a table sits right of every table it references
    deps = {n: set() for n in local}
    for f in fks:
        if f["tgt_schema"] == schema and f["tgt"] != f["src"]:
            deps[f["src"]].add(f["tgt"])
    depth, visiting = {}, set()

    def d(n):
        if n in depth:
            return depth[n]
        visiting.add(n)
        v = 0
        for m in deps[n]:
            if m not in visiting:
                v = max(v, d(m) + 1)
        visiting.discard(n)
        depth[n] = v
        return v

    for n in sorted(local):
        d(n)
    shift = 1 if stubs else 0
    levels = {}
    for n in local:
        levels.setdefault(depth[n] + shift, []).append(n)
    if stubs:
        levels[0] = list(stubs)
    nlev = max(levels) + 1 if levels else 0
    cols = [sorted(levels.get(i, [])) for i in range(nlev)]

    # neighbours for ordering (barycentre sweeps)
    nb = {k: set() for k in boxes}
    for f in fks:
        a = f["src"]
        b = f["tgt"] if f["tgt_schema"] == schema else f'{f["tgt_schema"]}.{f["tgt"]}'
        if a != b:
            nb[a].add(b)
            nb[b].add(a)

    def pos_map():
        pm = {}
        for col in cols:
            y = 0
            for n in col:
                pm[n] = y + boxes[n].h / 2
                y += boxes[n].h + BOX_GAP
        return pm

    for _ in range(6):
        for ci in list(range(1, nlev)) + list(range(nlev - 2, -1, -1)):
            pm = pos_map()
            def key(n, pm=pm):
                ys = [pm[m] for m in nb[n] if m in pm and m not in cols[ci]]
                return sum(ys) / len(ys) if ys else pm[n]
            cols[ci].sort(key=key)

    # ---- coordinates
    top = 90
    heights = [sum(boxes[n].h for n in c) + BOX_GAP * max(len(c) - 1, 0) for c in cols]
    maxh = max(heights + [0])
    x = 40
    for ci, col in enumerate(cols):
        cw = max([boxes[n].w for n in col] + [0])
        y = top + (maxh - heights[ci]) / 2
        for n in col:
            boxes[n].x, boxes[n].y = x + (cw - boxes[n].w) / 2 if ci == 0 and stubs else x, y
            y += boxes[n].h + BOX_GAP
        x += cw + COL_GAP

    # views grid (report schema, or views living in another schema)
    vboxes = []
    if views:
        vy = top + maxh + (60 if base else 0)
        vx, rowh, maxw = 40, 0, max(x - COL_GAP, 1500)
        if base:
            vy += 20
        for t in views:
            uses = ", ".join(sorted(t["uses"] or []))
            kind = "materialized view" if t["kind"] == "m" else "view"
            sub = kind + (f' · {t["rows"]:,} rows' if t["rows"] is not None else "") + trg_note(t["name"])
            bx = Box(f"{schema}.{t['name']}", t["name"], t["columns"], "view", color, sub)
            bx.tips = [f"reads: {uses}" if uses else "", trg_tip(t["name"])]
            if vx + bx.w > maxw and vx > 40:
                vx, vy, rowh = 40, vy + rowh + BOX_GAP, 0
            bx.x, bx.y = vx, vy
            vx += bx.w + 40
            rowh = max(rowh, bx.h)
            vboxes.append(bx)
        maxh = vy + rowh - top

    all_boxes = list(boxes.values()) + vboxes
    W = max([b.x + b.w for b in all_boxes] + [800]) + 140
    H = max([b.y + b.h for b in all_boxes] + [300]) + 50

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" width="{W:.0f}" height="{H:.0f}">',
             '<defs><marker id="arr-' + schema + '" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
             'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>',
             f'<rect width="100%" height="100%" fill="#fff"/>',
             f'<text x="40" y="40" font-family="{SANS}" font-size="22" font-weight="700" fill="#0f172a">'
             f'Schema <tspan fill="{color}">{esc(schema)}</tspan> - relational model</text>',
             f'<text x="40" y="64" font-family="{SANS}" font-size="12.5" fill="#475569">{esc(SCHEMA_TITLE.get(schema, ""))}'
             f' · {len(base)} tables, {len(views)} views, {len(fks)} foreign keys, {ntrg} trigger{"s" if ntrg != 1 else ""}'
             f' · read from the live catalog</text>']
    # edges first (under boxes)
    for i, f in enumerate(fks):
        a = boxes[f["src"]]
        bk = f["tgt"] if f["tgt_schema"] == schema else f'{f["tgt_schema"]}.{f["tgt"]}'
        b = boxes[bk]
        sy, ty = a.row_y(f["src_cols"][0]), b.row_y(f["tgt_cols"][0])
        dpath = edge_path(a, b, sy, ty, self_loop=(bk == f["src"]))
        ec = EDGE_COLORS[sum(map(ord, bk)) % len(EDGE_COLORS)] if bk not in stubs else "#94a3b8"
        title = f'{f["name"]}: {schema}.{f["src"]}({", ".join(f["src_cols"])}) → {f["tgt_schema"]}.{f["tgt"]}({", ".join(f["tgt_cols"])})'
        parts.append(f'<path class="fk" data-a="{esc(a.key)}" data-b="{esc(b.key)}" d="{dpath}" fill="none" stroke="{ec}" '
                     f'stroke-width="1.5" stroke-opacity="0.8" marker-end="url(#arr-{schema})"><title>{esc(title)}</title></path>')
        parts.append(f'<circle class="fk" data-a="{esc(a.key)}" data-b="{esc(b.key)}" cx="{dpath.split()[0][1:].split(",")[0]}" '
                     f'cy="{sy}" r="2.8" fill="{ec}"/>')
    for b in all_boxes:
        s = b.svg()
        tip = "\n".join(x for x in getattr(b, "tips", []) if x)
        if tip:
            s = s.replace("</g>", f'<title>{esc(tip)}</title></g>', 1)
        parts.append(s)
    parts.append("</svg>")
    return "".join(parts)


# ===================================================================== page
FONT_FILE = os.path.join(ROOT, "tools", "fonts", "InterVariable.woff2")   # Inter 4.1, SIL OFL (tools/fonts/Inter-LICENSE.txt)


def font_face():
    """Inter embedded as base64, so the page needs no font download and works offline."""
    if not os.path.exists(FONT_FILE):
        return ""
    with open(FONT_FILE, "rb") as f:
        data = base64.b64encode(f.read()).decode("ascii")
    return ("@font-face { font-family:Inter; font-style:normal; font-weight:100 900; font-display:swap;"
            f" src:url(data:font/woff2;base64,{data}) format('woff2'); }}")


def build_page(cat, tests, eer_pages, out_dir, git_rev):
    schemas = sorted({t["schema"] for t in cat["tables"]},
                     key=lambda s: (SCHEMA_ORDER.index(s) if s in SCHEMA_ORDER else 99, s))
    schemas = [s for s in schemas if any(t["schema"] == s for t in cat["tables"])]
    sections, nav = [], [("Explore", "records", "Table data")]

    def section(sid, group, title, svg, note=""):
        nav.append((group, sid, title))
        sections.append(f'<section class="diag" id="{sid}"><header><div><h2>{esc(title)}</h2>'
                        f'<p class="note">{esc(note)}</p></div>'
                        f'<div class="tools"><button data-z="-" title="Zoom out">−</button>'
                        f'<button data-z="fit">Fit</button><button data-z="1">100%</button>'
                        f'<button data-z="+" title="Zoom in">+</button><button data-z="full" title="Full screen">⛶</button>'
                        f'<button data-z="svg">SVG ↓</button></div></header>'
                        f'<div class="card view">{svg}</div></section>')

    for i, pg in enumerate(eer_pages):
        head, _, sub = pg.title.partition(" - ")
        if i:
            name, _, rest = sub.strip().partition(":")
            title, sub = f"{head.strip()} · {name.strip().lower()}", rest.strip()
        else:
            title, sub = "EER overview", "all modules and their links"
        section(f"eer-{i}", "EER v2 (conceptual)", title, pg.svg(), sub)
    for s in schemas:
        section(f"rel-{s}", "Relational schema (live DB)", f"{s}", relational_svg(s, cat), SCHEMA_TITLE.get(s, ""))

    # ---- summary cards
    ntab = sum(1 for t in cat["tables"] if t["kind"] in "rp")
    nview = sum(1 for t in cat["tables"] if t["kind"] in "vm")
    nrows = sum(t["rows"] or 0 for t in cat["tables"] if t["kind"] in "rp")
    passed = sum(1 for t in tests if t["passed"])
    failed = len(tests) - passed
    obj = cat.get("objects") or {}
    obj_rows = "".join(
        f'<tr><td><span class="dot" style="background:{SCHEMA_COLOR.get(s, "#475569")}"></span>{esc(s)}</td>'
        f'<td>{sum(1 for t in cat["tables"] if t["schema"] == s and t["kind"] in "rp")}</td>'
        f'<td>{sum(1 for t in cat["tables"] if t["schema"] == s and t["kind"] in "vm")}</td>'
        f'<td>{obj.get(s, {}).get("functions", 0)}</td><td>{obj.get(s, {}).get("triggers", 0)}</td>'
        f'<td>{obj.get(s, {}).get("indexes", 0)}</td><td>{obj.get(s, {}).get("types", 0)}</td>'
        f'<td>{sum(t["rows"] or 0 for t in cat["tables"] if t["schema"] == s and t["kind"] in "rp"):,}</td></tr>'
        for s in schemas)
    test_rows = "".join(
        f'<tr class="{"" if t["passed"] else "bad"}"><td>{t["test_no"]}</td><td>{esc(t["module"])}</td>'
        f'<td>{esc(t["name"])}</td><td><code>{esc(t["expected"])}</code></td><td><code>{esc(t["observed"])}</code></td>'
        f'<td><span class="pill {"ok" if t["passed"] else "bad"}">{"PASS" if t["passed"] else "FAIL"}</span></td></tr>'
        for t in tests)
    triggers = sorted(cat.get("triggers") or [],
                      key=lambda t: (SCHEMA_ORDER.index(t["schema"]) if t["schema"] in SCHEMA_ORDER else 99,
                                     t["schema"], t["table"], t["name"]))
    trg_rows = []
    for t in triggers:
        events, level, deferred, when = trigger_parts(t)
        flags = level + (" · deferred constraint" if deferred else "") + ("" if t["enabled"] else " · disabled")
        trg_rows.append(
            f'<tr><td><span class="dot" style="background:{SCHEMA_COLOR.get(t["schema"], "#475569")}"></span>'
            f'{esc(t["schema"])}</td><td><code>{wbr(t["table"])}</code></td><td><code>{wbr(t["name"])}</code></td>'
            f'<td>{esc(events)}<div class="sub">{esc(flags)}</div>'
            + (f'<div class="sub">when <code>{esc(when)}</code></div>' if when else "")
            + f'</td><td><code>{wbr(t["function"])}()</code></td></tr>')
    trg_rows = "".join(trg_rows)
    nav.append(("Results", "summary", "Summary & objects"))
    nav.append(("Results", "triggers", f"Triggers ({len(triggers)})"))
    nav.append(("Results", "tests", f"Tests ({passed}/{len(tests)})"))

    groups, nav_html = [], []
    for g, sid, title in nav:
        if g not in groups:
            if groups:
                nav_html.append("</div>")
            groups.append(g)
            nav_html.append(f'<div class="group"><h3>{NAV_ICON.get(g, "")}<span>{esc(g)}</span></h3>')
        nav_html.append(f'<a href="#{sid}" data-g="{esc(g)}">{esc(title)}</a>')
    nav_html.append("</div>")

    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    page = PAGE.format(
        font_face=font_face(), browser=page_asset("records.html"),
        browser_js=page_asset("records.js"), browser_css=page_asset("records.css"),
        snapshot=json.dumps(cat["snapshot"], separators=(",", ":")).replace("<", r"\u003c"),
        history="../GIT_HISTORY.txt" if os.path.isfile(os.path.join(ROOT, "GIT_HISTORY.txt"))
                else "https://github.com/Gestusition/lab-equipment-db/commits/main/",

        nav="".join(nav_html), sections="".join(sections), now=now, rev=esc(git_rev.split()[0]), dirty=" +" if " " in git_rev else "",
        server=esc(" ".join(cat["server"].split()[:2])), db=esc(cat["database"]),
        ntab=ntab, nview=nview, nfk=len(cat["fks"]), nrows=f"{nrows:,}", passed=passed, total=len(tests),
        failed_cls="bad" if failed else "ok", obj_rows=obj_rows, test_rows=test_rows,
        trg_rows=trg_rows, ntrg=len(triggers),
        neer=len(eer_pages), nrel=len(schemas))
    path = os.path.join(out_dir, "diagrams.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    return path, len(eer_pages) + len(schemas)


def _icon(d):
    return ('<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{d}</svg>')


NAV_ICON = {
    "EER v2 (conceptual)": _icon('<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>'
                                 '<path d="M10 6.5h4a3 3 0 0 1 3 3V14"/>'),
    "Relational schema (live DB)": _icon('<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13"/>'
                                         '<path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>'),
    "Results": _icon('<path d="M21 12a9 9 0 1 1-5.3-8.2"/><path d="m9 11 3 3L22 4"/>'),
}

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lab DB - all diagrams</title>
<style>
{font_face}
:root {{
  --primary:#3970ff; --primary-10:rgba(57,112,255,.1);
  --ink:#181a1e; --heading:#101828; --text:#404146; --text-2:#515357; --mute:#717377; --faint:#a0a1a6;
  --line:#eff1f5; --card-line:rgba(3,7,18,.1); --fill:rgba(3,7,18,.03); --fill-hover:rgba(3,7,18,.06);
  --ok:#15803d; --ok-bg:#f0fdf4; --bad:#b91c1c; --bad-bg:#fef2f2;
  --sans:Inter, "Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, Roboto, Helvetica, Arial, sans-serif;
  --display:var(--sans);
  --mono:Consolas, "Cascadia Mono", Menlo, "DejaVu Sans Mono", monospace;
  --header:68px; --sidebar:18rem;
}}
* {{ box-sizing:border-box }}
html {{ scroll-padding-top:calc(var(--header) + 24px) }}
body {{ margin:0; font:16px/24px var(--sans); color:var(--text); background:#fff; -webkit-font-smoothing:antialiased; }}
a {{ color:inherit; text-decoration:none }}
.ic {{ width:16px; height:16px; flex:none }}

/* ---------- header */
.top {{ position:sticky; top:0; z-index:30; background:rgba(255,255,255,.92); backdrop-filter:blur(8px);
        border-bottom:1px solid var(--line); }}
.top .bar {{ height:var(--header); display:flex; align-items:center; gap:16px; padding:0 32px 0 28px; }}
.brand {{ display:flex; align-items:center; gap:10px; margin-right:16px; font:600 17px/24px var(--display); color:var(--ink); letter-spacing:-.3px; white-space:nowrap }}
.brand .ic {{ width:22px; height:22px; color:var(--primary) }}
.bar .mid {{ flex:1; display:flex; justify-content:center; gap:12px }}
.search {{ position:relative; width:262px; height:36px; display:flex; align-items:center; gap:8px; padding:0 12px 0 14px;
           background:var(--fill); border-radius:8px; color:var(--mute); font-size:14px; }}
.search:focus-within {{ box-shadow:0 0 0 2px var(--primary-10); }}
.search input {{ all:unset; flex:1; min-width:0; color:var(--ink); font:14px/24px var(--sans) }}
.search input::placeholder {{ color:var(--mute) }}
.search kbd {{ font:600 12px/16px var(--sans); color:var(--mute) }}
.chip {{ height:36px; display:flex; align-items:center; gap:6px; padding:0 12px; border-radius:8px; background:#fff;
         border:1px solid var(--card-line); font-size:14px; color:var(--mute); white-space:nowrap }}
.chip b {{ color:var(--text); font-weight:500 }}
.bar .right {{ display:flex; align-items:center; gap:12px }}
.btn {{ display:flex; align-items:center; gap:8px; white-space:nowrap; font:500 14px/20px var(--sans); padding:8px 14px;
        border-radius:8px; color:#27282d; background:var(--fill) }}
.btn:hover {{ background:rgba(3,7,18,.1) }}
.btn.primary {{ background:var(--primary); color:#fff }} .btn.primary:hover {{ background:#2f62e8 }}
.btn.primary.bad {{ background:var(--bad) }}
.panel-btn {{ width:32px; height:32px; flex:none; display:grid; place-items:center; border:0; border-radius:8px; background:none;
              color:var(--mute); cursor:pointer }}
.panel-btn:hover {{ background:var(--fill); color:var(--ink) }} .panel-btn .ic {{ width:18px; height:18px }}
.panel-btn.toc-btn {{ display:none }}
html.nav-hidden .sidebar {{ display:none }} html.toc-hidden .toc {{ display:none !important }}

/* ---------- layout */
.layout {{ display:flex; padding:0 20px }}
.sidebar {{ position:sticky; top:var(--header); height:calc(100vh - var(--header)); width:var(--sidebar); flex:none;
            overflow-y:auto; border-right:1px solid var(--line); padding:20px 20px 40px 0; }}
.group + .group {{ border-top:1px solid var(--line); margin-top:16px; padding-top:20px }}
.group h3 {{ display:flex; align-items:center; gap:10px; margin:0 0 10px; padding-left:16px;
             font:700 12px/16px var(--sans); color:var(--ink) }}
.group h3 .ic {{ width:14px; height:14px }}
.group a {{ display:block; padding:6px 12px 6px 16px; border-radius:8px; font-size:14px; line-height:20px; color:var(--text) }}
.group a:hover {{ background:var(--fill) }}
.group a.on {{ background:var(--primary-10); color:var(--primary) }}
.group a.hide, .group.hide {{ display:none }}
.content {{ flex:1; min-width:0; padding:40px 40px 96px 88px }}
.toc {{ display:none }}
@media (min-width:1440px) {{
  .panel-btn.toc-btn {{ display:grid }}
  .toc {{ display:block; position:sticky; top:var(--header); height:calc(100vh - var(--header)); width:15rem; flex:none;
          overflow-y:auto; padding:40px 0 40px 32px }}
  .toc h2 {{ display:flex; align-items:center; gap:8px; margin:0 0 12px; font:500 14px/24px var(--display); color:var(--text) }}
  .toc a {{ display:block; padding:4px 0; font-size:14px; line-height:20px; color:var(--text-2) }}
  .toc a:hover {{ color:var(--ink) }} .toc a.on {{ color:var(--primary) }} .toc a.hide {{ display:none }}
}}

/* ---------- page head */
.hero {{ max-width:46rem }}
h1 {{ margin:0; font:600 30px/36px var(--display); letter-spacing:-.75px; color:var(--ink) }}
.lead {{ margin:8px 0 0; font-size:16px; line-height:26px; color:var(--text) }}
.meta {{ margin:6px 0 0; font-size:13px; line-height:20px; color:var(--mute) }}
.card {{ background:#fff; border:1px solid var(--card-line); border-radius:8px; overflow:hidden }}
.stats {{ margin:28px 0 0; display:grid; grid-template-columns:repeat(6,1fr); gap:1px; background:var(--line) }}
.stats > div {{ background:#fff; padding:14px 18px }}
.stats dt {{ font-size:13px; line-height:20px; color:var(--mute) }}
.stats dd {{ margin:2px 0 0; font:600 20px/28px var(--display); letter-spacing:-.4px; color:var(--ink);
             font-variant-numeric:tabular-nums }}
.stats .ok dd {{ color:var(--ok) }} .stats .bad dd {{ color:var(--bad) }}
.keys {{ margin:14px 0 0; display:flex; flex-wrap:wrap; align-items:center; gap:6px 18px; font-size:13px; line-height:20px; color:var(--mute) }}
.keys > span {{ display:inline-flex; align-items:center; gap:6px }}
.k {{ font:700 10.5px/16px var(--sans); font-style:normal; padding:0 5px; border-radius:4px }}
.k.pk {{ color:#b45309; background:#fef3e2 }} .k.fk {{ color:#2563eb; background:#eaf1ff }} .k.uq {{ color:#7c3aed; background:#f3edff }}
.k.dash {{ width:18px; height:12px; padding:0; border:1.5px dashed var(--faint); border-radius:3px }}
.keys .hint {{ margin-left:auto }}
.keys code, td code {{ font:13px/20px var(--mono); color:var(--ink); background:var(--fill); border:1px solid var(--line);
                         border-radius:6px; padding:1px 6px }}

/* ---------- sections */
section {{ margin-top:56px }}
section > header {{ display:flex; align-items:flex-end; gap:16px; margin-bottom:18px; flex-wrap:wrap }}
section > header > div:first-child {{ flex:1; min-width:240px }}
section h2 {{ margin:0; font:600 24px/32px var(--display); letter-spacing:-.6px; color:var(--heading) }}
.note {{ margin:4px 0 0; font-size:14px; line-height:24px; color:var(--mute) }}
.tools {{ display:flex; gap:6px }}
.tools button {{ height:32px; min-width:32px; padding:0 10px; border-radius:8px; border:1px solid var(--card-line); background:#fff;
                 font:400 14px/20px var(--sans); color:var(--text); cursor:pointer }}
.tools button:hover {{ border-color:var(--primary); color:var(--primary) }}
.view {{ overflow:auto; max-height:82vh; cursor:grab; background:#fff }}
.view.drag {{ cursor:grabbing; user-select:none }}
.view svg {{ display:block; margin:0 auto }}
section.full {{ position:fixed; inset:0; z-index:50; margin:0; padding:16px 20px; background:#fff }}
section.full .view {{ max-height:none; height:calc(100vh - 100px) }}
.fk {{ transition:opacity .12s, stroke-width .12s }}
svg.focus .fk {{ opacity:.08 }} svg.focus .fk.hl {{ opacity:1; stroke-width:3 }}
svg.focus .tbl {{ opacity:.35 }} svg.focus .tbl.hl {{ opacity:1 }}
.tbl {{ cursor:pointer }}

/* ---------- tables */
.scroll {{ max-height:80vh; overflow:auto }}
table.grid {{ border-collapse:collapse; width:100%; font-size:14px; line-height:24px }}
table.grid th {{ position:sticky; top:0; z-index:1; background:#fff; text-align:left; font-weight:600; color:var(--ink);
                 padding:10px 14px; border-bottom:1px solid var(--card-line); white-space:nowrap }}
table.grid td {{ padding:10px 14px; border-bottom:1px solid var(--line); color:var(--text-2); vertical-align:top }}
table.grid tr:last-child td {{ border-bottom:0 }}
table.grid tbody tr:hover td {{ background:#fafbfc }}
.dot {{ display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:8px; vertical-align:1px }}
.sub {{ color:var(--mute); font-size:13px; line-height:20px }}
.pill {{ display:inline-block; font:600 12px/20px var(--sans); padding:0 8px; border-radius:999px }}
.pill.ok {{ color:var(--ok); background:var(--ok-bg) }} .pill.bad {{ color:var(--bad); background:var(--bad-bg) }}
tr.bad td {{ background:var(--bad-bg) }}
#triggers td:first-child {{ white-space:nowrap }} #triggers td:nth-child(n+2):not(:nth-child(4)) code {{ background:none; border:0; padding:0 }} #triggers td:nth-child(4) {{ overflow-wrap:anywhere }}

@media (max-width:1023px) {{
  .sidebar, .bar .mid .chip, .bar .right .btn:not(.primary) {{ display:none }}
  .layout {{ padding:0 }} .content {{ padding:28px 16px 64px }}
  .top .bar {{ padding:0 16px; gap:12px }} .brand {{ margin-right:0 }}
  .sidebar {{ display:none; position:fixed; left:0; top:var(--header); z-index:40; background:#fff; width:min(18rem, 85vw);
             padding:16px 12px 40px; box-shadow:0 12px 32px rgba(3,7,18,.16) }}
  html.nav-shown .sidebar {{ display:block }}
  h1 {{ font-size:26px; line-height:32px }}
  .stats {{ grid-template-columns:repeat(3,1fr) }} .keys .hint {{ margin-left:0 }}
}}
@media (max-width:640px) {{ .search {{ display:none }} .brand span {{ display:none }} .stats {{ grid-template-columns:repeat(2,1fr) }} }}
{browser_css}
</style></head><body>
<header class="top">
 <div class="bar">
  <button class="panel-btn nav-btn" type="button" title="Hide or show the sidebar" aria-label="Toggle sidebar"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/></svg></button>
  <a class="brand" href="#top">""" + NAV_ICON["Relational schema (live DB)"].replace("{", "{{").replace("}", "}}") + """<span>Lab &amp; Equipment DB</span></a>
  <div class="mid">
   <label class="search"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
    <input id="q" type="search" placeholder="Search..." autocomplete="off" aria-label="Search diagrams"><kbd>Ctrl K</kbd></label>
   <span class="chip" title="uncommitted changes are marked with +">commit <b>{rev}{dirty}</b></span>
  </div>
  <div class="right">
   <span class="btn">{server}</span>
   <button class="panel-btn toc-btn" type="button" title="Hide or show On this page" aria-label="Toggle On this page"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M15 4v16"/></svg></button>
   <a class="btn primary {failed_cls}" href="#tests">Tests {passed}/{total} <svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg></a>
  </div>
 </div>
</header>
<div class="layout">
<aside class="sidebar">{nav}</aside>
<main class="content" id="top">
<div class="hero">
<h1>Lab &amp; Equipment DB</h1>
<p class="lead">Browse laboratory records, inspect relationships and review the database tests.</p>
<p class="meta">Generated {now} from the live catalog of <b>{db}</b> · {neer} EER pages, {nrel} relational diagrams</p>
</div>
<div class="resources"><a href="../docs/FINAL_REPORT.pdf">Final report (PDF)</a><a href="../docs/FINAL_REPORT.tex">Report TeX</a><a href="../docs/230303054_POLATKAN_EER_v2.pdf">EER (PDF)</a><a href="../docs/230303054_POLATKAN_EER_v2.tex">EER TeX</a><a href="{history}">Git history</a></div>
<dl class="card stats">
 <div><dt>Tables</dt><dd>{ntab}</dd></div>
 <div><dt>Views</dt><dd>{nview}</dd></div>
 <div><dt>Foreign keys</dt><dd>{nfk}</dd></div>
 <div><dt>Triggers</dt><dd>{ntrg}</dd></div>
 <div><dt>Table rows</dt><dd>{nrows}</dd></div>
 <div class="{failed_cls}"><dt>Tests passed</dt><dd>{passed}/{total}</dd></div>
</dl>
{browser}
<script id="snapshot" type="application/json">{snapshot}</script>
<script>{browser_js}</script>
<div class="keys">
 <span><i class="k pk">PK</i>primary key</span><span><i class="k fk">FK</i>foreign key</span><span><i class="k uq">UQ</i>unique</span>
 <span><code>type?</code>nullable</span><span><i class="k dash"></i>other module</span>
 <span class="hint">Drag to pan · Ctrl + wheel to zoom · click a table to trace its keys</span>
</div>
{sections}
<section id="summary"><header><div><h2>Database objects per schema</h2><p class="note">counted from the live catalog</p></div></header>
<div class="card scroll"><table class="grid"><thead><tr><th>schema</th><th>tables</th><th>views</th><th>functions</th><th>triggers</th><th>indexes</th><th>types</th><th>rows</th></tr></thead><tbody>{obj_rows}</tbody></table></div></section>
<section id="triggers"><header><div><h2>Triggers</h2><p class="note">{ntrg} triggers read from pg_trigger (partition clones and internal FK triggers left out)</p></div></header>
<div class="card scroll"><table class="grid"><thead><tr><th>schema</th><th>table</th><th>trigger</th><th>fires on</th><th>function</th></tr></thead><tbody>{trg_rows}</tbody></table></div></section>
<section id="tests"><header><div><h2>Test results</h2><p class="note">tests/95_tests.sql: expected vs observed outcome (accept or SQLSTATE)</p></div></header>
<div class="card scroll"><table class="grid"><thead><tr><th>#</th><th>module</th><th>test</th><th>expected</th><th>observed</th><th>result</th></tr></thead><tbody>{test_rows}</tbody></table></div></section>
</main>
<aside class="toc"><h2><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 6h16M4 12h10M4 18h13"/></svg>On this page</h2><div id="toc"></div></aside>
</div>
<script>
document.querySelectorAll('section.diag').forEach(sec => {{
  const view = sec.querySelector('.view'), svg = view.querySelector('svg');
  const W = +svg.getAttribute('width'), H = +svg.getAttribute('height');
  let z = 1;
  const set = v => {{ z = Math.max(0.1, Math.min(4, v)); svg.setAttribute('width', W * z); svg.setAttribute('height', H * z); }};
  const fit = () => set(Math.min((view.clientWidth - 4) / W, 1.4));
  fit(); addEventListener('resize', () => {{ if (sec.dataset.auto !== '0') fit(); }});
  sec.querySelectorAll('.tools button').forEach(b => b.onclick = () => {{
    const a = b.dataset.z; sec.dataset.auto = '0';
    if (a === '+') set(z * 1.25); else if (a === '-') set(z / 1.25); else if (a === '1') set(1);
    else if (a === 'fit') {{ sec.dataset.auto = '1'; fit(); }}
    else if (a === 'full') {{ sec.classList.toggle('full'); fit(); }}
    else if (a === 'svg') {{
      const blob = new Blob([svg.outerHTML.replace(/width="[^"]*" height="[^"]*"/, `width="${{W}}" height="${{H}}"`)], {{type:'image/svg+xml'}});
      const l = document.createElement('a'); l.href = URL.createObjectURL(blob); l.download = sec.id + '.svg'; l.click();
    }}
  }});
  view.addEventListener('wheel', e => {{
    if (!e.ctrlKey) return; e.preventDefault(); sec.dataset.auto = '0';
    const r = view.getBoundingClientRect(), fx = (view.scrollLeft + e.clientX - r.left) / z, fy = (view.scrollTop + e.clientY - r.top) / z;
    set(z * (e.deltaY < 0 ? 1.15 : 1 / 1.15));
    view.scrollLeft = fx * z - (e.clientX - r.left); view.scrollTop = fy * z - (e.clientY - r.top);
  }}, {{passive:false}});
  let d = null;
  view.addEventListener('mousedown', e => {{ d = {{x:e.clientX, y:e.clientY, l:view.scrollLeft, t:view.scrollTop, moved:false}}; view.classList.add('drag'); }});
  addEventListener('mousemove', e => {{ if (!d) return; const dx = e.clientX - d.x, dy = e.clientY - d.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true; view.scrollLeft = d.l - dx; view.scrollTop = d.t - dy; }});
  addEventListener('mouseup', () => {{ if (d) {{ view.classList.remove('drag'); view.dataset.moved = d.moved ? '1' : ''; }} d = null; }});
  svg.querySelectorAll('.tbl').forEach(g => g.addEventListener('click', ev => {{
    if (view.dataset.moved) return; ev.stopPropagation();
    const t = g.dataset.t, on = svg.classList.contains('focus') && g.classList.contains('hl') && svg.dataset.sel === t;
    svg.querySelectorAll('.hl').forEach(n => n.classList.remove('hl'));
    if (on) {{ svg.classList.remove('focus'); svg.dataset.sel = ''; return; }}
    svg.classList.add('focus'); svg.dataset.sel = t; g.classList.add('hl');
    svg.querySelectorAll('.fk').forEach(p => {{ if (p.dataset.a === t || p.dataset.b === t) {{
      p.classList.add('hl'); const o = p.dataset.a === t ? p.dataset.b : p.dataset.a;
      svg.querySelectorAll('.tbl').forEach(x => {{ if (x.dataset.t === o) x.classList.add('hl'); }}); }} }});
  }}));
  svg.addEventListener('click', () => {{ if (view.dataset.moved) return; svg.classList.remove('focus'); svg.querySelectorAll('.hl').forEach(n => n.classList.remove('hl')); }});
}});
addEventListener('keydown', e => {{
  if (e.key === 'Escape') document.querySelectorAll('section.full').forEach(s => s.classList.remove('full'));
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {{ e.preventDefault(); q.focus(); q.select(); }}
}});
// "On this page": the sections of the group being read
const side = [...document.querySelectorAll('.sidebar .group a')];
const toc = document.getElementById('toc');
side.forEach(a => {{ const c = a.cloneNode(true); toc.appendChild(c); }});
const tocLinks = [...toc.querySelectorAll('a')];
const mark = id => {{
  const cur = side.find(a => a.getAttribute('href') === '#' + id); if (!cur) return;
  const g = cur.dataset.g;
  side.forEach(a => a.classList.toggle('on', a === cur));
  tocLinks.forEach(a => {{ a.classList.toggle('on', a.getAttribute('href') === '#' + id); a.classList.toggle('hide', a.dataset.g !== g); }});
}};
const io = new IntersectionObserver(es => es.forEach(e => {{ if (e.isIntersecting) mark(e.target.id); }}), {{rootMargin:'-40% 0px -55% 0px'}});
document.querySelectorAll('main section').forEach(s => io.observe(s));
mark(document.querySelector('main section').id);
// side panels: hide / show, remembered per browser
const root = document.documentElement, narrow = () => matchMedia('(max-width:1023px)').matches;
const remember = (k, v) => {{ try {{ localStorage.setItem(k, v ? '1' : ''); }} catch (e) {{}} }};
const recall = k => {{ try {{ return localStorage.getItem(k) === '1'; }} catch (e) {{ return false; }} }};
const refit = () => dispatchEvent(new Event('resize'));
root.classList.toggle('nav-hidden', recall('lab-nav-hidden')); root.classList.toggle('toc-hidden', recall('lab-toc-hidden'));
document.querySelector('.nav-btn').onclick = () => {{
  if (narrow()) root.classList.toggle('nav-shown');
  else {{ remember('lab-nav-hidden', root.classList.toggle('nav-hidden')); refit(); }}
}};
document.querySelector('.toc-btn').onclick = () => {{ remember('lab-toc-hidden', root.classList.toggle('toc-hidden')); refit(); }};
side.forEach(a => a.addEventListener('click', () => root.classList.remove('nav-shown')));
refit();
// search filters the sidebar; Enter jumps to the first match
const q = document.getElementById('q');
q.addEventListener('input', () => {{
  const v = q.value.trim().toLowerCase();
  side.forEach(a => a.classList.toggle('hide', !!v && !a.textContent.toLowerCase().includes(v) && !a.dataset.g.toLowerCase().includes(v)));
  document.querySelectorAll('.sidebar .group').forEach(g => g.classList.toggle('hide', !g.querySelector('a:not(.hide)')));
}});
q.addEventListener('keydown', e => {{
  if (e.key === 'Enter') {{ const a = side.find(a => !a.classList.contains('hide')); if (a) {{ location.hash = a.getAttribute('href'); q.blur(); }} }}
  if (e.key === 'Escape') {{ q.value = ''; q.dispatchEvent(new Event('input')); q.blur(); }}
}});
</script></body></html>
"""


def generate(psql="psql", host="localhost", port="5432", user="postgres", db="labdb", out=None, log=print):
    """Regenerates docs/EER_v2.html and <out>/diagrams.html. Returns the page path."""
    out = out or os.path.join(ROOT, "output")
    os.makedirs(out, exist_ok=True)
    args = argparse.Namespace(psql=psql, host=host, port=str(port), user=user, db=db)
    eer_html = build_eer.build()                      # refreshes docs/EER_v2.html
    log(f"  EER v2 html      {eer_html}")
    cat = psql_json(args, CATALOG_SQL)
    cat["snapshot"] = data_snapshot(args, cat)
    try:
        tests = psql_json(args, TESTS_SQL)
    except RuntimeError:
        tests = []
    try:
        rev = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", ROOT, "status", "--porcelain"], capture_output=True, text=True).stdout.strip()
        rev = (rev or "?") + (" (+ uncommitted changes)" if dirty else "")
    except OSError:
        rev = "?"
    if not os.path.exists(os.path.join(ROOT, ".git")):
        rev = "?"
        history_path = os.path.join(ROOT, "GIT_HISTORY.txt")
        if os.path.isfile(history_path):
            with open(history_path, encoding="utf-8-sig") as f:
                match = re.search(r"Submitted revision: ([a-f0-9]{40})", f.read())
            if match:
                rev = match[1][:7]
    path, n = build_page(cat, tests, list(build_eer.PAGES), out, rev)
    log(f"  Diagrams page    {path}   ({n} diagrams)")
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--psql", default="psql")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", default="5432")
    ap.add_argument("--user", default="postgres")
    ap.add_argument("--db", default="labdb")
    ap.add_argument("--out", default=os.path.join(ROOT, "output"))
    a = ap.parse_args()
    generate(a.psql, a.host, a.port, a.user, a.db, a.out)


if __name__ == "__main__":
    main()
