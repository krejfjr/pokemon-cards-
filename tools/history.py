"""Price history for the graph on the card page.

us  TCGplayer market prices, once a week, from TCGCSV (https://tcgcsv.com, thank you!)
eu  daily Cardmarket prices, from the price guide Cardmarket publishes

Both are written as small files, spread by product number, so a phone only loads one of them:
  meta.json   {"d":[days since 1970, ...]}
  <n>.json    {"d":the same days,"p":{"<product>":{"<version>":[index of the first day, cents, cents, ...]}}}   0 = no price that day
"""
import datetime, json, os, pathlib, re, subprocess, sys, tempfile, time, traceback, urllib.error, urllib.request

PARTS = 512
RULES = 2  # raise this to build the US history again
AGENT = {"User-Agent": "Ninepocket/1.0 (+https://krejfjr.github.io/pokemon-cards-/)"}
CSV = "https://tcgcsv.com/"
GUIDE = "https://downloads.s3.cardmarket.com/productCatalog/priceGuide/price_guide_6.json"
POKEMON = (3, 85)  # Pokémon and Pokémon Japan
ZERO = datetime.date(1970, 1, 1)
today = (datetime.datetime.now(datetime.timezone.utc).date() - ZERO).days
date = lambda n: (ZERO + datetime.timedelta(n)).isoformat()
slug = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def get(url, tries=4):
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            if n == tries - 1:
                raise
            if e.code == 429:
                # we were asked to slow down: TCGCSV pauses an address for ten minutes
                wait = e.headers.get("Retry-After") or ""
                time.sleep(max(660, int(wait) if wait.isdigit() else 0))
                continue
        except OSError:
            if n == tries - 1:
                raise
        time.sleep(15 * (n + 1))


def load(folder):
    """-> days, {(product, version): {day: cents}}"""
    f = folder / "meta.json"
    meta = json.loads(f.read_text()) if f.exists() else {}
    if not meta or (folder.name == "us" and meta.get("rules") != RULES):
        return [], {}
    days, series = meta["d"], {}
    for part in folder.glob("[0-9]*.json"):
        got = json.loads(part.read_text())
        for pid, versions in got.get("p", got).items():
            for k, (first, *cents) in versions.items():
                series[(int(pid), k)] = {days[first + i]: c for i, c in enumerate(cents) if c}
    return days, series


def save(folder, days, series):
    folder.mkdir(parents=True, exist_ok=True)
    at = {d: i for i, d in enumerate(days)}
    parts = [{} for _ in range(PARTS)]
    for (pid, k), v in sorted(series.items()):
        ix = {at[d]: c for d, c in v.items() if d in at}
        if ix:
            a, b = min(ix), max(ix)
            parts[pid % PARTS].setdefault(str(pid), {})[k] = [a] + [ix.get(i, 0) for i in range(a, b + 1)]
    for n, p in enumerate(parts):
        (folder / f"{n}.json").write_text(json.dumps({"d": days, "p": p}, separators=(",", ":")))
    (folder / "meta.json").write_text(json.dumps({"d": days, "rules": RULES}, separators=(",", ":")))
    size = sum(f.stat().st_size for f in folder.glob("*.json"))
    print(f"{len(days)} days {date(days[0])} to {date(days[-1])}, {len(series)} series, {size / 1e6:.1f} MB")


def add(series, day, rows):
    n = 0
    for p in rows:
        c = round((p.get("marketPrice") or 0) * 100)  # what it sold for; asking prices can be anything
        if c > 0:
            series.setdefault((p["productId"], slug(p.get("subTypeName") or "normal")), {})[day] = c
            n += 1
    return n


def archive(day):
    """one day of all prices, None if there is no usable file for that day. Files are kept, so none is fetched twice"""
    keep = pathlib.Path(os.environ.get("KEEP", tempfile.gettempdir()))
    keep.mkdir(parents=True, exist_ok=True)
    file = keep / f"{date(day)}.7z"
    if not file.exists():
        raw = get(f"{CSV}archive/tcgplayer/prices-{date(day)}.ppmd.7z")
        time.sleep(8)
        if not raw:
            return None
        file.write_bytes(raw)
    rows = []
    with tempfile.TemporaryDirectory() as t:
        out = subprocess.run(["7z", "x", "-y", "-bd", f"-o{t}", str(file)] + [f"-ir!{date(day)}/{c}/*" for c in POKEMON],
                             capture_output=True, text=True)
        if out.returncode:
            print("7z", date(day), out.returncode, (out.stderr or out.stdout)[-300:].replace("\n", " "))
        for f in pathlib.Path(t).rglob("prices"):
            try:
                rows += json.loads(f.read_text()).get("results") or []
            except ValueError:
                print("unreadable", f.relative_to(t))
    return rows


def us(folder):
    days, series = load(folder)
    if not days:
        # once: every two weeks for the last year, every four weeks before that. The archive starts on 8 February 2024
        start = (datetime.date(2024, 2, 8) - ZERO).days
        want = [d for i, d in enumerate(range(today - 1, start - 1, -7)) if i % (2 if i <= 52 else 4) == 0]
        for d in sorted(want):
            rows = archive(d)
            if not rows:
                rows, d = archive(d + 1), d + 1
            if not rows:
                print("nothing for", date(d))
                continue
            print(date(d), add(series, d, rows), flush=True)
            days.append(d)
        if len(days) < 40 or len(series) < 20000:
            sys.exit(f"only {len(days)} days and {len(series)} series")
    elif today - days[-1] >= 7:
        n = 0
        for c in POKEMON:
            for g in json.loads(get(f"{CSV}tcgplayer/{c}/groups"))["results"]:
                raw = get(f"{CSV}tcgplayer/{c}/{g['groupId']}/prices")
                n += add(series, today, json.loads(raw).get("results") or []) if raw else 0
                time.sleep(0.15)
        if n < 20000:
            sys.exit(f"only {n} prices")
        days.append(today)
        days = thin(days, 371, 28)
    else:
        return print("nothing to do")
    save(folder, days, series)


def thin(days, keep, gap):
    """days older than keep stay only when they are at least gap apart"""
    out = []
    for d in days:
        if today - d <= keep or not out or d - out[-1] >= gap:
            out.append(d)
    return out


def euro(row, reverse):
    """the same rule as the daily price list of the site"""
    s = "-holo" if reverse else ""
    pos = lambda k: row.get(k + s) if isinstance(row.get(k + s), (int, float)) and row.get(k + s) > 0 else 0
    low, every = pos("low"), [v for v in map(pos, ("trend", "avg7", "avg30", "avg")) if v]
    return next((v for v in every if not (low and v < low / 3)), every[0] if every else 0)


def eu(folder):
    days, series = load(folder)
    if days and days[-1] >= today and "p" in json.loads((folder / "0.json").read_text()):
        return print("nothing to do")
    links = json.loads(pathlib.Path("price-ids.json").read_text())
    ids = {abs(i) for side in ("w", "e") for s in links[side].values() for v in s.values() for i in (v if isinstance(v, list) else [v]) if i}
    guide, n = json.loads(get(GUIDE)), 0
    if guide.get("version") != 1:
        sys.exit("the price file has a new format")
    for row in guide["priceGuides"]:
        if row["idProduct"] in ids:
            for k, rev in (("n", False), ("r", True)):
                c = round(euro(row, rev) * 100)
                if c > 0:
                    series.setdefault((row["idProduct"], k), {})[today] = c
                    n += 1
    if n < 10000:
        sys.exit(f"only {n} prices")
    save(folder, thin(sorted({*days, today}), 45, 7), series)


if __name__ == "__main__":
    try:
        {"us": us, "eu": eu}[sys.argv[1]](pathlib.Path(sys.argv[2]))
    except Exception:
        # shown on the page of the run
        print("::error::" + traceback.format_exc().replace("%", "%25").replace("\n", "%0A"))
        sys.exit(1)
