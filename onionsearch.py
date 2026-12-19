#!/usr/bin/env python3
"""Onion search aggregator (Tor via curl socks5h). Stdlib only.

Engines (verified 2026-12): ahmia, torch, onionland, tordex, darksearch,
tor66, excavator, vormweb, ddg (DuckDuckGo onion, .onion results only by default).

Examples:
  python3 onionsearch.py -q "forum" --pages 1-50 --year 2026 -o onion_2026.jsonl
  python3 onionsearch.py -q "forum" --engines tor66,tordex,onionland --pages 1-5 -o out.jsonl
  python3 onionsearch.py --check

Notes:
  - Needs Tor SOCKS5 (default 127.0.0.1:9050) + curl.
  - Single-page engines: ahmia (100 results), torch, vormweb.
    Paginated: onionland, tordex, darksearch (max 4), tor66, excavator, ddg.
    Engines stop early when a page returns 0 results or HTTP 429.
  - --year YYYY keeps results whose date matches YYYY; undated results are kept
    unless --strict-year is given (most engines expose no date).
  - excavator result URLs are session-bound /out/ redirects (need same Tor browser session).
"""
import argparse, csv, html, json, re, subprocess, sys, time
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"

HOST = {
    "ahmia": "juhanurmihxlp77nkq76byazcldy2hlmovfu2epvl5ankdibsot4csyd.onion",
    "torch": "torchdeedp3i2jigzjdmfpn5ttjhthh5wbmda2rr3jvqjg5p77c54dqd.onion",
    "onionland": "3bbad7fauom4d6sgppalyqddsqbf5u5p56b5k5uk2zxsy3d6ey2jobad.onion",
    "tordex": "tordexu73joywapk2txdr54jed4imqledpcvcuf75qsas2gwdgksvnyd.onion",
    "darksearch": "darkzqtmbdeauwq5mzcmgeeuhet42fhfjj4p5wbak3ofx2yqgecoeqyd.onion",
    "tor66": "tor66sewebgixwhcqfnp5inzp5x5uohhdy3kvtnyfxc2e5mxiuh34iid.onion",
    "excavator": "2fd6cemt4gmccflhm6imvdfvli3nf7zn6rfrwpsy7uhxrgbypvwf5fad.onion",
    "vormweb": "volkancfgpi4c7ghph6id2t7vcntenuly66qjt6oedwtjmyj4tkk5oqd.onion",
    "ddg": "duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion",
}
SINGLE_PAGE = {"ahmia", "torch", "vormweb"}
ALL = list(HOST)


def fetch(url, tor, timeout=45):
    cmd = ["curl", "-sSL", "-m", str(timeout), "--socks5-hostname", tor, "-A", UA,
           "-w", "\n%{http_code}", url]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, errors="ignore", timeout=timeout + 15)
    except subprocess.TimeoutExpired:
        return 0, ""
    body, _, code = p.stdout.rpartition("\n")
    return (int(code) if code.strip().isdigit() else 0), body


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", s or ""))).strip()


def year_of(date):
    m = re.search(r"\b(?:19|20)\d{2}\b", date or "")
    return int(m.group(0)) if m else None


def res(engine, page, title, url, desc="", date=None, **extra):
    d = {"engine": engine, "page": page, "title": title, "url": url,
         "description": desc, "date": date}
    d.update(extra)
    return d


def key_of(url):
    u = urlparse(url)
    return (u.netloc.lower() + u.path.rstrip("/")) if u.netloc else url.lower()


# ---------- URL builders ----------
def build_url(engine, q, page, ctx, tor, timeout):
    h = HOST[engine]
    qq = quote_plus(q)
    if engine == "ahmia":
        if "ahmia" not in ctx:
            _, home = fetch(f"http://{h}/", tor, timeout)
            m = re.search(r'id="searchForm".*?<input type="hidden" name="([^"]+)" value="([^"]+)"', home, re.S)
            ctx["ahmia"] = m.groups() if m else None
        tok = ctx.get("ahmia")
        extra = f"&{tok[0]}={tok[1]}" if tok else ""
        return f"http://{h}/search/?q={qq}{extra}"
    if engine == "torch":
        return f"http://{h}/search?query={qq}"
    if engine == "onionland":
        return f"http://{h}/search?q={qq}&page={page}"
    if engine == "tordex":
        return f"http://{h}/search?query={qq}&page={page}"
    if engine == "darksearch":
        return f"http://{h}/search?q={qq}&p={page}"
    if engine == "tor66":
        return f"http://{h}/search?q={qq}&sorttype=rel&page={page}"
    if engine == "excavator":
        return f"http://{h}/search?query={qq}&page={page}"
    if engine == "vormweb":
        return f"http://{h}/search?q={qq}"
    if engine == "ddg":
        return f"http://{h}/lite/?q={qq}&s={(page - 1) * 10}"
    raise ValueError(engine)


# ---------- Parsers ----------
def parse_ahmia(body, page, **kw):
    out = []
    for b in body.split('<li class="result">')[1:]:
        m = re.search(r'<h4>\s*<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>', b, re.S)
        c = re.search(r'<cite>(.*?)</cite>', b, re.S)
        if not m or not c:
            continue
        url = c.group(1).strip()
        if not url.startswith("http"):
            url = "http://" + url
        d = re.search(r'<p>(.*?)</p>', b, re.S)
        ts = re.search(r'class="lastSeen"[^>]*data-timestamp="([^"]+)"', b)
        out.append(res("ahmia", page, clean(m.group(2)), url,
                       clean(d.group(1)) if d else "", ts.group(1) if ts else None))
    return out


def parse_torch(body, page, **kw):
    out = []
    for b in body.split('<article class="result')[1:]:
        if "result-ad" in b[:40]:
            continue
        m = re.search(r'<h2 class="result-title"><a href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m:
            continue
        d = re.search(r'<p class="result-desc">(.*?)</p>', b, re.S)
        out.append(res("torch", page, clean(m.group(2)), html.unescape(m.group(1)),
                       clean(d.group(1)) if d else ""))
    return out


def parse_onionland(body, page, **kw):
    out = []
    for b in body.split('<div class="result-block">')[1:]:
        if "/ads/click" in b[:700] or "sponsored-text" in b[:700]:
            continue
        t = re.search(r'<div class="title">(.*?)</div>', b, re.S)
        a = re.search(r'<a[^>]*>(.*?)</a>', t.group(1), re.S) if t else None
        if not a:
            continue
        l = re.search(r'<div class="link">(.*?)</div>', b, re.S)
        url = re.sub(r"^Ad\s+", "", clean(l.group(1)) if l else "").strip()
        if not url.startswith("http"):
            um = re.search(r"https?://[a-z2-7]{16,56}\.onion[^\s<\"']*", b)
            url = um.group(0) if um else ""
        if not url:
            continue
        d = re.search(r'<div class="desc">(.*?)</div>', b, re.S)
        out.append(res("onionland", page, clean(a.group(1)), url,
                       clean(d.group(1)) if d else ""))
    return out


def parse_tordex(body, page, **kw):
    out = []
    for b in body.split('<div class="result d-flex gap-3">')[1:]:
        m = re.search(r'<h5[^>]*>\s*<a href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m:
            continue
        d = re.search(r'<p[^>]*id="desc"[^>]*>(.*?)</p>', b, re.S)
        out.append(res("tordex", page, clean(m.group(2)), html.unescape(m.group(1)),
                       clean(d.group(1)) if d else ""))
    return out


def parse_darksearch(body, page, **kw):
    out = []
    for b in body.split('<div class="single-res')[1:]:
        t = re.search(r'<div class="title">(.*?)</div>', b, re.S)
        o = re.search(r'<span class="onion">(.*?)</span>', b, re.S)
        if not t or not o:
            continue
        host = clean(o.group(1))
        url = host if host.startswith("http") else "http://" + host
        if not url.endswith("/"):
            url += "/"
        d = re.search(r'<div class="desc"[^>]*>(.*?)</div>', b, re.S)
        out.append(res("darksearch", page, clean(t.group(1)), url,
                       clean(d.group(1)) if d else ""))
    return out


def parse_tor66(body, page, **kw):
    out = []
    pat = re.compile(r"<b><a href=['\"](http[^'\"]+)['\"][^>]*>(.*?)</a></b>\s*<br\s*/?>"
                     r"\s*(.*?)\s*<br\s*/?>\s*<a href=", re.S)
    for m in pat.finditer(body):
        out.append(res("tor66", page, clean(m.group(2)), html.unescape(m.group(1)),
                       clean(m.group(3))))
    return out


def parse_excavator(body, page, **kw):
    i = body.find("SEARCH RESULTS")
    if i < 0:
        return []
    out = []
    for b in body[i:].split('<div class="mx-auto">')[1:]:
        m = re.search(r'<h6 class="text-truncate">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m:
            continue
        d = re.search(r'<p class="text-truncate">(.*?)</p>', b, re.S)
        out.append(res("excavator", page, clean(m.group(2)), html.unescape(m.group(1)),
                       clean(d.group(1)) if d else "", note="session-bound /out/ redirect"))
    return out


def parse_vormweb(body, page, **kw):
    out = []
    for b in body.split('<div class="query-box">')[1:]:
        m = re.search(r'<a id="urllink" href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m:
            continue
        d = re.search(r'<li><i>(.*?)</i></li>', b, re.S)
        dt = re.search(r'Zuletzt aktualisiert:\s*([^<]+)', b)
        out.append(res("vormweb", page, clean(m.group(2)), html.unescape(m.group(1)),
                       clean(d.group(1)) if d else "", dt.group(1).strip() if dt else None))
    return out


def parse_ddg(body, page, **kw):
    out = []
    pats = [
        re.compile(r"(?s)<a[^>]*href=[\"']([^\"']*uddg=[^\"']+)[\"'][^>]*class=['\"]result-link['\"][^>]*>(.*?)</a>(.*?)(?=<a[^>]*uddg=|</table>)"),
        re.compile(r"(?s)<a[^>]*class=['\"]result-link['\"][^>]*href=[\"']([^\"']*uddg=[^\"']+)[\"'][^>]*>(.*?)</a>(.*?)(?=<a[^>]*uddg=|</table>)"),
    ]
    for pat in pats:
        for m in pat.finditer(body):
            qs = parse_qs(urlparse(m.group(1)).query)
            u = unquote(qs.get("uddg", [""])[0])
            if not u:
                continue
            sn = re.search(r"class=['\"]result-snippet['\"][^>]*>(.*?)</td>", m.group(3), re.S)
            out.append(res("ddg", page, clean(m.group(2)), u, clean(sn.group(1)) if sn else ""))
    return out


PARSERS = {
    "ahmia": parse_ahmia, "torch": parse_torch, "onionland": parse_onionland,
    "tordex": parse_tordex, "darksearch": parse_darksearch, "tor66": parse_tor66,
    "excavator": parse_excavator, "vormweb": parse_vormweb, "ddg": parse_ddg,
}


# ---------- Driver ----------
def run_engine(name, q, pages, args, ctx, log):
    st = {"pages": 0, "raw": 0, "errors": 0, "note": ""}
    todo = [1] if name in SINGLE_PAGE else pages
    out = []
    for idx, page in enumerate(todo):
        url = build_url(name, q, page, ctx, args.tor, args.timeout)
        code, body = fetch(url, args.tor, args.timeout)
        tries = 0
        while code == 429 and tries < args.retry_429:
            tries += 1
            wait = 20 * tries
            log(f"[{name}] HTTP 429, sleeping {wait}s ...")
            time.sleep(wait)
            code, body = fetch(url, args.tor, args.timeout)
        if code != 200:
            st["errors"] += 1
            log(f"[{name}] page {page}: HTTP {code or 'conn-error'}")
            if code == 429:
                st["note"] = "rate limited (429); stopped early"
                break
            continue
        rows = PARSERS[name](body, page)
        if name == "ddg" and not args.include_clearnet:
            rows = [r for r in rows if ".onion" in (urlparse(r["url"]).netloc or "")]
        st["pages"] += 1
        st["raw"] += len(rows)
        log(f"[{name}] page {page}: {len(rows)} results")
        out.extend(rows)
        if not rows and page > todo[0]:
            st["note"] = f"no results on page {page}; stopped"
            break
        if idx + 1 < len(todo) and args.delay > 0:
            time.sleep(args.delay)
    return out, st


def parse_pages(s):
    pages = []
    for part in s.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            pages += list(range(int(a), int(b) + 1))
        elif part:
            pages.append(int(part))
    return sorted(set(p for p in pages if p > 0))


def main():
    ap = argparse.ArgumentParser(description="Multi-engine onion search via Tor (curl socks5h)")
    ap.add_argument("-q", "--query")
    ap.add_argument("--pages", default="1-50", help="e.g. 1-50 or 1,2,10")
    ap.add_argument("--engines", default="all", help="comma list or all: " + ",".join(ALL))
    ap.add_argument("--year", type=int, help="keep results dated to this year (undated kept unless --strict-year)")
    ap.add_argument("--strict-year", action="store_true", help="drop undated results when --year is set")
    ap.add_argument("--tor", default="127.0.0.1:9050")
    ap.add_argument("--timeout", type=int, default=45)
    ap.add_argument("--delay", type=float, default=1.5, help="seconds between page requests")
    ap.add_argument("--retry-429", type=int, default=2)
    ap.add_argument("--include-clearnet", action="store_true", help="keep non-.onion DDG results")
    ap.add_argument("-o", "--out", default="onion_results.jsonl")
    ap.add_argument("--csv", help="also write CSV to this path")
    ap.add_argument("--check", action="store_true", help="probe engine homepages and exit")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    log = (lambda m: None) if args.quiet else (lambda m: print(m, file=sys.stderr, flush=True))

    if args.check:
        for name in ALL:
            t0 = time.time()
            code, body = fetch(f"http://{HOST[name]}/", args.tor, 25)
            print(f"{name:10s} HTTP {code or 'ERR':>4}  {len(body):>7} bytes  {time.time() - t0:.1f}s")
        return
    if not args.query:
        ap.error("-q/--query is required (or use --check)")

    names = ALL if args.engines.strip().lower() == "all" else [e.strip() for e in args.engines.split(",") if e.strip()]
    bad = [n for n in names if n not in HOST]
    if bad:
        ap.error(f"unknown engine(s): {', '.join(bad)}; known: {', '.join(ALL)}")
    pages = parse_pages(args.pages)
    if not pages:
        ap.error("--pages produced no page numbers")

    ctx, merged, stats = {}, {}, {}
    for name in names:
        rows, st = run_engine(name, args.query, pages, args, ctx, log)
        stats[name] = st
        for r in rows:
            r["year"] = year_of(r.get("date"))
            k = key_of(r["url"])
            if k in merged:
                if name not in merged[k]["sources"]:
                    merged[k]["sources"].append(name)
            else:
                r["sources"] = [name]
                merged[k] = r

    kept = []
    for r in merged.values():
        if args.year:
            if r["year"] == args.year or (r["year"] is None and not args.strict_year):
                kept.append(r)
        else:
            kept.append(r)

    with open(args.out, "w", encoding="utf-8") as f:
        for r in kept:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if args.csv:
        fields = ["engine", "page", "title", "url", "description", "date", "year", "sources"]
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            for r in kept:
                w.writerow({**r, "sources": "|".join(r["sources"])})

    print(f"{'engine':10s} {'pages':>5s} {'raw':>5s} {'err':>3s}  note")
    for name in names:
        st = stats[name]
        print(f"{name:10s} {st['pages']:>5d} {st['raw']:>5d} {st['errors']:>3d}  {st['note']}")
    dated = sum(1 for r in kept if r["year"])
    undated = sum(1 for r in kept if not r["year"])
    tag = f" (year {args.year})" if args.year else ""
    print(f"unique results: {len(merged)}  kept{tag}: {len(kept)}  dated: {dated}  undated: {undated}")
    print(f"written: {args.out}" + (f"  csv: {args.csv}" if args.csv else ""))


if __name__ == "__main__":
    main()
