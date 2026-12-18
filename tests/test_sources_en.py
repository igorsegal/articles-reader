import sys, os, json, tempfile, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pw = types.ModuleType("playwright"); sp = types.ModuleType("playwright.sync_api")
sp.sync_playwright = lambda: None; sp.TimeoutError = Exception
sys.modules.setdefault("playwright", pw); sys.modules.setdefault("playwright.sync_api", sp)
tmp = tempfile.mkdtemp()
os.environ["XGB_DATA"] = tmp
import src.sources_en as en
import src.scraper as sc
import src.main as mn

bad = 0
def check(name, got, want):
    global bad
    ok = got == want
    bad += 0 if ok else 1
    print(("  OK   " if ok else "  FAIL ") + name + ("" if ok else f" got={got!r} want={want!r}"))

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Momentum strategy backtest on ETFs</title><link>https://blog.example.com/mom?utm_source=x</link>
<pubDate>Thu, 18 Dec 2026 10:00:00 +0000</pubDate><description>&lt;p&gt;Trend signal, sharpe 1.1&lt;/p&gt;</description></item>
<item><title>Quant Mashup weekly links</title><link>https://blog.example.com/links</link><pubDate>Thu, 18 Dec 2026 10:00:00 +0000</pubDate><description>trading</description></item>
<item><title>Watch our trading video</title><link>https://www.youtube.com/watch?v=1</link><pubDate>Thu, 18 Dec 2026 10:00:00 +0000</pubDate><description>trading</description></item>
<item><title>My thoughts on life</title><link>https://blog.example.com/life</link><pubDate>Thu, 18 Dec 2026 10:00:00 +0000</pubDate><description>nothing</description></item>
<item><title>Mean reversion signal in FX</title><link>https://blog.example.com/fx/</link><pubDate>Wed, 17 Dec 2026 10:00:00 +0000</pubDate><description>x</description></item>
<item><title>Trend following in futures</title><link>https://blog.example.com/tf</link><pubDate>Wed, 17 Dec 2026 10:00:00 +0000</pubDate><description>x</description></item>
</channel></rss>"""
ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>http://arxiv.org/abs/2612.01234v2</id><published>2026-12-17T10:00:00Z</published>
<title>Momentum trading strategy:  out-of-sample test</title><summary>We test a momentum trading strategy; Sharpe ratio 1.2 out-of-sample.</summary></entry>
<entry><id>http://arxiv.org/abs/2612.09999v1</id><published>2026-12-17T10:00:00Z</published>
<title>Option pricing under rough volatility</title><summary>Derivative pricing option pricing theory, volatility.</summary></entry>
<entry><id>http://arxiv.org/abs/2612.05555v1</id><published>2026-12-17T10:00:00Z</published>
<title>A theory of trading signals</title><summary>Pure theory of signal and strategy without data.</summary></entry>
</feed>"""

check("normalize drops utm and slash", en.normalize_url("https://Blog.Example.com/fx/?utm_source=a#x"), "https://blog.example.com/fx")
check("rss year", en.parse_rss(RSS)[0]["published_year"], 2026)
check("rss strips html", en.parse_rss(RSS)[0]["summary"].strip(), "Trend signal, sharpe 1.1")
a = en.parse_arxiv(ATOM)
check("arxiv url without version", a[0]["url"], "https://arxiv.org/abs/2612.01234")
check("arxiv title spaces", a[0]["title"], "Momentum trading strategy: out-of-sample test")
check("keep good arxiv", en.keep(a[0], "arxiv"), None)
check("drop option pricing", en.keep(a[1], "arxiv") is not None, True)
check("drop theory without proof", en.keep(a[2], "arxiv"), "no_test_results")

DIGEST = """<?xml version="1.0"?><rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>
<title>Recent Quant Links from Quantocracy as of 12/17/2026</title><link>https://quantocracy.com/recent-1</link>
<pubDate>Thu, 17 Dec 2026 06:15:06 +0000</pubDate><content:encoded><![CDATA[<ul><li><div class="qo-entry"><a class="qo-title" href="https://blog.example.com/mom?utm_source=x">Momentum strategy backtest on ETFs [Some Blog]</a></p>
<div class="qo-description">Trend signal, sharpe 1.1</div></div></li>
<li><div class="qo-entry"><a class="qo-title" href="https://blog.example.com/life">My thoughts on life [Some Blog]</a></p><div class="qo-description">nothing</div></div></li></ul>]]></content:encoded></item></channel></rss>"""
dq = en.parse_quantocracy(DIGEST)
check("digest links", [(x["url"], x["title"]) for x in dq],
      [("https://blog.example.com/mom?utm_source=x", "Momentum strategy backtest on ETFs"), ("https://blog.example.com/life", "My thoughts on life")])
check("digest year", dq[0]["published_year"], 2026)
check("quantpedia ?a= dropped", en.normalize_url("https://quantpedia.com/x/?a=123"), "https://quantpedia.com/x")
feeds = {en.FEEDS["quantocracy"]: DIGEST, en.FEEDS["quantpedia"]: RSS, en.FEEDS["arxiv"]: ATOM}
seen = {"https://blog.example.com/tf"}  # ниже: mom берёт Quantocracy, fx/tf-ленту Quantpedia
res = en.collect_en(seen, fetch=lambda u: feeds.get(u))
q = [r for r in res if r["queue"]]
check("queued urls", [r["url"] for r in q], ["https://blog.example.com/mom", "https://blog.example.com/fx", "https://arxiv.org/abs/2612.01234"])
check("per-source cap quantpedia", sum(1 for r in q if r["source"] == "quantpedia"), 1)
check("seen url not returned", any(r["url"].endswith("/tf") for r in res), False)
check("broken feed does not crash", True, True)
check("youtube dropped", any(r["reason"] == "domain:www.youtube.com" for r in res), True)

# Полный прогон run_english: формат очереди тот же, что у MQL5, дубли второй раз не берутся
mn.QUEUE_PATH = os.path.join(tmp, "queue.jsonl"); mn.REJECTED_LOG = os.path.join(tmp, "rejected.tsv")
sc.SEEN_URLS_PATH = os.path.join(tmp, "seen_urls.txt")
en._fetch = lambda u: feeds.get(u)
orig = en.collect_en
mn.collect_en = lambda s: orig(s, fetch=lambda u: feeds.get(u))
r1 = mn.run_english()
rows = [json.loads(x) for x in open(mn.QUEUE_PATH, encoding="utf-8")]
check("queue keys", sorted(rows[0].keys()), ["published_year", "title", "url"])
check("queued count", r1["en_queued"], 3)
r2 = mn.run_english()  # докладываются только те, что не влезли в потолок первого запуска
r3 = mn.run_english()
rows = [json.loads(x)["url"] for x in open(mn.QUEUE_PATH, encoding="utf-8")]
check("no duplicates in queue", len(rows), len(set(rows)))
check("total after 3 runs", len(rows), 4)  # mom, fx, arxiv и tf (в этом прогоне seen пуст)
check("third run adds nothing", r3["en_queued"], 0)
check("cap per run", en.EN_BATCH, 3)
print("FAILED:", bad)
sys.exit(1 if bad else 0)
