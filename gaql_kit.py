#!/usr/bin/env python3
"""gaql-kit: armar, revisar, ejecutar y resumir consultas GAQL de Google Ads API (solo stdlib)."""
import argparse, csv, json, os, re, sys, urllib.error, urllib.parse, urllib.request

DEFAULT_VERSION = "v22"
RANGES = {"TODAY", "YESTERDAY", "LAST_7_DAYS", "LAST_14_DAYS", "LAST_30_DAYS", "THIS_MONTH", "LAST_MONTH",
          "LAST_BUSINESS_WEEK", "THIS_WEEK_SUN_TODAY", "THIS_WEEK_MON_TODAY", "LAST_WEEK_SUN_SAT", "LAST_WEEK_MON_SUN"}
RESOURCES = {"campaign", "ad_group", "ad_group_ad", "keyword_view", "search_term_view", "customer",
             "ad_group_criterion", "campaign_budget", "geographic_view", "landing_page_view"}


# ---------- build ----------
def build_query(resource, fields, where=(), during=None, order_by=None, desc=False, limit=None):
    if not fields:
        raise ValueError("hace falta al menos un campo")
    parts = ["SELECT " + ", ".join(fields), "FROM " + resource]
    conds = list(where)
    if during:
        conds.append(f"segments.date DURING {during.upper()}")
    if conds:
        parts.append("WHERE " + " AND ".join(conds))
    if order_by:
        parts.append("ORDER BY " + order_by + (" DESC" if desc else ""))
    if limit:
        parts.append(f"LIMIT {int(limit)}")
    return "\n".join(parts)


# ---------- lint ----------
def lint(query):
    """Devuelve lista de (nivel, mensaje). Chequeos heuristicos, no reemplaza la validacion de la API."""
    out = []
    q = " ".join(query.split())
    m = re.match(r"(?is)^SELECT\s+(.+?)\s+FROM\s+(\w+)(?:\s+WHERE\s+(.+?))?(?:\s+ORDER BY\s+(.+?))?(?:\s+LIMIT\s+(\S+))?\s*(?:PARAMETERS .*)?$", q)
    if not m:
        return [("error", "no parsea como SELECT ... FROM ... [WHERE] [ORDER BY] [LIMIT]")]
    select, frm, where, order, limit = m.groups()
    fields = [f.strip() for f in select.split(",")]
    if frm.lower() not in RESOURCES:
        out.append(("aviso", f"recurso '{frm}' no esta en la lista conocida de esta herramienta"))
    for f in fields:
        if not re.fullmatch(r"[a-z_]+(\.[a-z_]+)+", f):
            out.append(("error", f"campo mal formado: '{f}' (se espera recurso.campo en snake_case)"))
    if len(fields) != len(set(fields)):
        out.append(("error", "hay campos repetidos en SELECT"))
    seg = [f for f in fields if f.startswith("segments.")]
    if any(f.startswith("metrics.") for f in fields) and not seg and not (where and "segments.date" in where):
        out.append(("aviso", "pedis metricas sin segments.date: trae el total historico"))
    if seg and not (where and "segments.date" in where) and any(f.startswith("segments.date") for f in seg):
        out.append(("aviso", "segmentas por fecha sin filtrar segments.date: puede devolver muchisimas filas"))
    if where:
        for d in re.findall(r"DURING\s+(\w+)", where, re.I):
            if d.upper() not in RANGES:
                out.append(("error", f"rango DURING desconocido: {d}"))
        if re.search(r"cost_micros\s*[><=]+\s*\d+\.\d+", where):
            out.append(("error", "cost_micros es entero (micros), no admite decimales"))
        if re.search(r"=\s*\"", where):
            out.append(("aviso", "GAQL usa comillas simples para strings: 'valor'"))
    if order:
        of = re.sub(r"\s+(ASC|DESC)$", "", order.strip(), flags=re.I)
        if of not in fields and not (where and of in where):
            out.append(("aviso", f"ORDER BY {of} no esta en SELECT"))
    if limit is None and any(f.startswith("metrics.") for f in fields):
        out.append(("info", "sin LIMIT: considerar uno si es solo para explorar"))
    return out


# ---------- report ----------
def snake(s):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", s).lower()


def flatten(row, prefix=""):
    flat = {}
    for k, v in row.items():
        key = f"{prefix}{snake(k)}"
        if isinstance(v, dict):
            flat.update(flatten(v, key + "."))
        else:
            flat[key] = v
    return flat


def rows_from_response(data):
    """Acepta searchStream (lista de lotes), search (dict con results) o lista de filas."""
    if isinstance(data, dict):
        data = [data]
    rows = []
    for item in data:
        rows.extend(item.get("results", [item] if "results" not in item else []))
    return [flatten(r) for r in rows]


def enrich(rows):
    for r in rows:
        if "metrics.cost_micros" in r:
            r["cost"] = round(float(r.pop("metrics.cost_micros")) / 1e6, 2)
        clicks = float(r.get("metrics.clicks", 0) or 0)
        impr = float(r.get("metrics.impressions", 0) or 0)
        conv = float(r.get("metrics.conversions", 0) or 0)
        if "metrics.clicks" in r and "metrics.impressions" in r:
            r["ctr_%"] = round(100 * clicks / impr, 2) if impr else 0.0
        if "cost" in r and "metrics.clicks" in r:
            r["cpc"] = round(r["cost"] / clicks, 2) if clicks else 0.0
        if "cost" in r and "metrics.conversions" in r:
            r["cpa"] = round(r["cost"] / conv, 2) if conv else None
    return rows


def render(rows, fmt="table"):
    if not rows:
        return "(sin filas)"
    cols = list(dict.fromkeys(k for r in rows for k in r))
    if fmt == "csv":
        import io
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        return buf.getvalue().rstrip()
    cells = [[("-" if r.get(c) is None else str(r.get(c, ""))) for c in cols] for r in rows]
    widths = [max(len(c), *(len(x[i]) for x in cells)) for i, c in enumerate(cols)]
    line = lambda xs: "  ".join(x.ljust(w) for x, w in zip(xs, widths))
    return "\n".join([line(cols), line(["-" * w for w in widths])] + [line(x) for x in cells])


# ---------- run (REST) ----------
def _post(url, body, headers):
    req = urllib.request.Request(url, json.dumps(body).encode(), headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"error HTTP {e.code} de la API: {e.read().decode(errors='replace')[:800]}")


def access_token(env):
    if env.get("GOOGLE_ADS_ACCESS_TOKEN"):
        return env["GOOGLE_ADS_ACCESS_TOKEN"]
    need = ["GOOGLE_ADS_CLIENT_ID", "GOOGLE_ADS_CLIENT_SECRET", "GOOGLE_ADS_REFRESH_TOKEN"]
    if any(k not in env for k in need):
        raise SystemExit("falta GOOGLE_ADS_ACCESS_TOKEN o (CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN)")
    data = urllib.parse.urlencode({"client_id": env[need[0]], "client_secret": env[need[1]],
                                   "refresh_token": env[need[2]], "grant_type": "refresh_token"}).encode()
    url = env.get("GOOGLE_OAUTH_TOKEN_URL", "https://oauth2.googleapis.com/token")
    with urllib.request.urlopen(urllib.request.Request(url, data), timeout=60) as r:
        return json.load(r)["access_token"]


def run_query(query, env=os.environ):
    for k in ("GOOGLE_ADS_DEVELOPER_TOKEN", "GOOGLE_ADS_CUSTOMER_ID"):
        if k not in env:
            raise SystemExit(f"falta la variable {k}")
    headers = {"Authorization": "Bearer " + access_token(env), "developer-token": env["GOOGLE_ADS_DEVELOPER_TOKEN"],
               "Content-Type": "application/json"}
    if env.get("GOOGLE_ADS_LOGIN_CUSTOMER_ID"):
        headers["login-customer-id"] = env["GOOGLE_ADS_LOGIN_CUSTOMER_ID"].replace("-", "")
    base = env.get("GOOGLE_ADS_API_BASE", "https://googleads.googleapis.com")
    cid = env["GOOGLE_ADS_CUSTOMER_ID"].replace("-", "")
    url = f"{base}/{env.get('GOOGLE_ADS_API_VERSION', DEFAULT_VERSION)}/customers/{cid}/googleAds:searchStream"
    return _post(url, {"query": query}, headers)


# ---------- CLI ----------
def main(argv=None):
    p = argparse.ArgumentParser(prog="gaql-kit", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="arma una consulta GAQL")
    b.add_argument("resource")
    b.add_argument("-f", "--field", action="append", required=True)
    b.add_argument("-w", "--where", action="append", default=[])
    b.add_argument("--during")
    b.add_argument("--order-by")
    b.add_argument("--desc", action="store_true")
    b.add_argument("--limit", type=int)
    l = sub.add_parser("lint", help="revisa una consulta (texto o archivo, '-' = stdin)")
    l.add_argument("query")
    r = sub.add_parser("report", help="resume un JSON de respuesta (archivo o '-')")
    r.add_argument("file")
    r.add_argument("--format", choices=["table", "csv"], default="table")
    x = sub.add_parser("run", help="ejecuta la consulta contra la API (searchStream)")
    x.add_argument("query")
    x.add_argument("--format", choices=["table", "csv", "json"], default="table")
    a = p.parse_args(argv)

    def text(s):
        return sys.stdin.read() if s == "-" else (open(s).read() if os.path.isfile(s) else s)

    if a.cmd == "build":
        try:
            print(build_query(a.resource, a.field, a.where, a.during, a.order_by, a.desc, a.limit))
        except ValueError as e:
            sys.exit(f"error: {e}")
    elif a.cmd == "lint":
        res = lint(text(a.query))
        for lvl, msg in res:
            print(f"[{lvl}] {msg}")
        if not res:
            print("OK: sin observaciones")
        return 1 if any(l == "error" for l, _ in res) else 0
    elif a.cmd == "report":
        data = json.loads(sys.stdin.read() if a.file == "-" else open(a.file).read())
        print(render(enrich(rows_from_response(data)), a.format))
    elif a.cmd == "run":
        q = text(a.query)
        if any(l == "error" for l, _ in lint(q)):
            sys.exit("la consulta tiene errores de lint; corre `lint` primero")
        data = run_query(q)
        print(json.dumps(data, indent=2) if a.format == "json" else render(enrich(rows_from_response(data)), a.format))
    return 0


if __name__ == "__main__":
    sys.exit(main())
