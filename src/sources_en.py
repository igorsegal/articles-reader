"""Английские источники: Quantocracy, Quantpedia, arXiv q-fin.
Читаем только ленты (RSS/Atom/API) обычными запросами, без браузера и без текста статей.
В очередь идёт то же, что у MQL5: ссылка, заголовок, год. Ошибка источника не мешает остальным."""
import html as _html
import os
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Callable, Dict, List, Optional, Set
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

UA = "articles-reader/1.0 (research feed reader)"
TIMEOUT = 30
# Не больше стольких новых ссылок за запуск (запуск раз в 4 часа, то есть не больше 6 * EN_BATCH в сутки).
EN_BATCH = int(os.getenv("XGB_EN_BATCH", "3"))
PER_SOURCE = {"quantocracy": 1, "quantpedia": 1, "arxiv": 1}  # потолок на источник, чтобы один не забивал остальные

FEEDS = {
    "quantocracy": "https://feeds.feedburner.com/Quantocracy",
    "quantpedia": "https://quantpedia.com/feed/",
    "arxiv": ("https://export.arxiv.org/api/query?search_query="
              "cat:q-fin.TR+OR+cat:q-fin.ST+OR+cat:q-fin.PM+OR+cat:q-fin.CP"
              "&sortBy=submittedDate&sortOrder=descending&max_results=60"),
}

# Сайты, которые сборщик всё равно не прочтёт (видео, соцсети, закрытые платформы)
SKIP_DOMAINS = ("youtube.com", "youtu.be", "twitter.com", "x.com", "linkedin.com", "facebook.com",
                "reddit.com", "t.me", "podcasts.apple.com", "spotify.com", "papers.ssrn.com", "ssrn.com")

# Нужна идея входа или признак, значит что-то про торговлю
EDGE = ["trading", "strateg", "signal", "momentum", "mean reversion", "mean-reversion", "trend", "predict",
        "forecast", "anomal", "factor", "alpha", "carry", "regime", "volatility", "backtest", "portfolio",
        "arbitrage", "machine learning", "classif", "reversal", "breakout", "seasonal"]
# Чистая теория и не наш рынок
NOISE = ["option pricing", "derivative pricing", "credit risk", "insurance", "blockchain", "defi", "mining",
         "central bank", "macroeconom", "climate", "esg", "bank ", "pension", "cryptocurrenc", "bitcoin",
         "ethereum", "market making", "limit order book", "high-frequency", "lob "]
# Свидетельство, что идею проверяли на данных
PROOF = ["backtest", "back-test", "out-of-sample", "out of sample", "empirical", "sharpe", "profit",
         "returns", "outperform", "walk-forward", "historical", "performance"]
# Для arXiv строже: в описании должно быть слово про саму торговую идею
ARXIV_CORE = ["trading strateg", "trading signal", "backtest", "back-test", "out-of-sample", "out of sample",
              "momentum", "mean reversion", "mean-reversion", "trend-following", "trend following", "anomal",
              "alpha", "return predict", "predict returns", "excess return", "long-short", "long short", "sharpe"]
TITLE_STOP = ["quantpedia in ", "podcast", "webinar", "interview", "newsletter", "weekly", "monthly", "job", "hiring", "conference",
              "course", "review of the week", "reading list", "links", "roundup", "round-up", "quant mashup"]


def _fetch(url: str) -> Optional[str]:
    """Текст ответа или None. Одна повторная попытка; ошибки не пробрасываем."""
    for attempt in (1, 2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/xml,text/xml,*/*"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:
            print(f"  [EN] {url[:60]}: попытка {attempt} не вышла: {type(e).__name__}: {e}")
            time.sleep(3)
    return None


def _txt(el, tag: str, ns: str = "") -> str:
    x = el.find(ns + tag)
    return re.sub(r"\s+", " ", _html.unescape(x.text or "")).strip() if x is not None and x.text else ""


def _year(s: str) -> Optional[int]:
    m = re.search(r"(20\d{2})", s or "")
    if m:
        return int(m.group(1))
    try:  # RSS: "Thu, 18 Dec 2026 10:00:00 +0000"
        return datetime.strptime(s[:25].strip(), "%a, %d %b %Y %H:%M:%S").year
    except Exception:
        return None


def normalize_url(url: str) -> str:
    """Без меток отслеживания и без #якоря: чтобы одна и та же ссылка не попала дважды."""
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "fbclid", "ref", "source"))]
    path = p.path.rstrip("/") if p.path != "/" else p.path
    if p.netloc.lower().endswith("quantpedia.com"):
        q = []  # у Quantpedia в ссылках из Quantocracy висит ?a=..., статья та же
    return urlunsplit((p.scheme or "https", p.netloc.lower(), path, urlencode(q), ""))


def parse_rss(xml: str) -> List[Dict]:
    out = []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return out
    for it in root.iter("item"):
        desc = re.sub(r"<[^>]+>", " ", _html.unescape(_txt(it, "description")))
        out.append({"url": _txt(it, "link"), "title": _txt(it, "title"), "summary": re.sub(r"\s+", " ", desc),
                    "published_year": _year(_txt(it, "pubDate"))})
    return out


def parse_quantocracy(xml: str) -> List[Dict]:
    """Лента Quantocracy состоит из дневных подборок «Recent Quant Links»: настоящие статьи лежат внутри них."""
    from bs4 import BeautifulSoup
    out = []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return out
    ce = "{http://purl.org/rss/1.0/modules/content/}encoded"
    for it in root.iter("item"):
        body = it.find(ce)
        year = _year(_txt(it, "pubDate"))
        if body is None or not body.text:
            continue
        soup = BeautifulSoup(body.text, "lxml")
        for a in soup.select("a.qo-title"):
            d = a.find_next("div", class_="qo-description")
            title = re.sub(r"\s+\[[^\]]+\]\s*$", "", re.sub(r"\s+", " ", a.get_text(" ", strip=True)))  # без «[Источник]»
            out.append({"url": a.get("href", ""), "title": title, "published_year": year,
                        "summary": re.sub(r"\s+", " ", d.get_text(" ", strip=True)) if d else ""})
    return out


def parse_arxiv(xml: str) -> List[Dict]:
    ns = "{http://www.w3.org/2005/Atom}"
    out = []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return out
    for e in root.iter(ns + "entry"):
        raw_id = _txt(e, "id", ns)  # http://arxiv.org/abs/2512.01234v2
        m = re.search(r"arxiv\.org/abs/([^\s]+?)(?:v\d+)?$", raw_id)
        if not m:
            continue
        out.append({"url": f"https://arxiv.org/abs/{m.group(1)}", "title": _txt(e, "title", ns),
                    "summary": _txt(e, "summary", ns), "published_year": _year(_txt(e, "published", ns))})
    return out


def keep(item: Dict, source: str) -> Optional[str]:
    """None = берём. Иначе причина отказа. Решаем по заголовку и короткому описанию."""
    title = (item.get("title") or "").lower()
    blob = f"{title} {(item.get('summary') or '').lower()}"
    if not item.get("url") or not title:
        return "empty"
    host = urlsplit(item["url"]).netloc.lower()
    if any(host == d or host.endswith("." + d) for d in SKIP_DOMAINS):
        return f"domain:{host}"
    for w in TITLE_STOP:
        if w in title:
            return f"title:{w.strip()}"
    if sum(blob.count(w) for w in EDGE) < 1:
        return "no_trading_logic"
    for w in NOISE:
        if w in title:
            return f"noise:{w.strip()}"
    if source == "arxiv":  # у arXiv есть краткое изложение: требуем и тему, и проверку на данных
        if sum(blob.count(w) for w in NOISE) >= 2:
            return "noise"
        if sum(blob.count(w) for w in EDGE) < 2:
            return "no_trading_logic"
        if sum(blob.count(w) for w in PROOF) < 1:
            return "no_test_results"
        if sum(blob.count(w) for w in ARXIV_CORE) < 1:
            return "no_core_words"
    return None


PARSERS: Dict[str, Callable[[str], List[Dict]]] = {"quantocracy": parse_quantocracy, "quantpedia": parse_rss,
                                                    "arxiv": parse_arxiv}


def collect_en(seen: Set[str], fetch: Callable[[str], Optional[str]] = _fetch) -> List[Dict]:
    """Новые подходящие материалы из лент. seen пополняем сами; отсеянные возвращаем с queue=False (main пишет их в rejected.tsv)."""
    result: List[Dict] = []
    for name, url in FEEDS.items():
        if sum(1 for r in result if r["queue"]) >= EN_BATCH:
            break
        xml = fetch(url)
        if not xml:
            print(f"  [EN] {name}: лента не открылась, пропуск")
            continue
        items = PARSERS[name](xml)
        taken = new = 0
        for it in items:
            u = normalize_url(it["url"]) if it.get("url") else ""
            it["url"] = u
            if not u or u in seen or u.replace("https://", "http://") in seen:
                continue
            new += 1
            reason = keep(it, name)
            seen.add(u)
            it["reason"] = reason
            it["source"] = name
            if reason:
                result.append({**it, "queue": False})  # отсеянные тоже вернём: main запишет их в seen и rejected
                continue
            if taken >= PER_SOURCE[name] or sum(1 for r in result if r["queue"]) >= EN_BATCH:
                seen.discard(u)  # не взяли из-за потолка: вернёмся в следующий раз
                continue
            taken += 1
            result.append({**it, "queue": True})
        print(f"  [EN] {name}: в ленте {len(items)}, новых {new}, берём {taken}")
    return result
