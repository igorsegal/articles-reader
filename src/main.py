import json
import os
import re
import time

try:
    from src.scraper import append_seen_url, collect_batch, load_seen_urls, save_cursor
    from src.prefilter import prefilter, stats
    from src.sources_en import collect_en
except ImportError:
    from scraper import append_seen_url, collect_batch, load_seen_urls, save_cursor
    from prefilter import prefilter, stats
    from sources_en import collect_en

QUEUE_PATH = os.path.join(os.getenv("XGB_DATA", "data"), "queue.jsonl")
REJECTED_LOG = os.path.join(os.getenv("XGB_DATA", "data"), "rejected.tsv")


def _article_id(url: str) -> str:
    m = re.search(r"/articles/(\d+)", url)
    return m.group(1) if m else re.sub(r"\W+", "_", url)[-60:]


def save_candidate(art: dict) -> None:
    """В очередь идут только ссылка, заголовок и год: тексты чужих статей здесь не храним."""
    os.makedirs(os.path.dirname(QUEUE_PATH), exist_ok=True)
    with open(QUEUE_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps({k: art.get(k) for k in ("url", "title", "published_year")}, ensure_ascii=False) + "\n")


def log_rejected(art: dict, reason: str) -> None:
    os.makedirs(os.path.dirname(REJECTED_LOG), exist_ok=True)
    with open(REJECTED_LOG, "a", encoding="utf-8") as f:
        f.write(f"{art['url']}\t{reason}\t{art['title']}\t{stats(art)}\n")
    if os.getenv("XGB_DATA", "data") != "data":  # тестовый режим: тексты отсеянных тоже сохраняем
        d = os.path.join(os.path.dirname(REJECTED_LOG), "rejected_texts")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, _article_id(art["url"]) + ".json"), "w", encoding="utf-8") as f:
            json.dump({**art, "reason": reason}, f, ensure_ascii=False)


def _status_path() -> str:
    return os.path.join(os.getenv("XGB_DATA", "data"), "last_run.json")


def _write_status(d: dict) -> None:
    os.makedirs(os.path.dirname(_status_path()), exist_ok=True)
    tmp = _status_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _status_path())  # файл появляется целиком, не наполовину


def _queue_count() -> int:
    if not os.path.exists(QUEUE_PATH):
        return 0
    with open(QUEUE_PATH, encoding="utf-8") as f:
        return sum(1 for x in f if x.strip())


def run() -> None:
    started = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
    status = {"status": "running", "started_utc": started, "batch": os.getenv("XGB_BATCH", "15")}
    _write_status(status)
    try:
        stats_run = _run_inner()
        status.update({"status": "finished", **stats_run})
    except BaseException as e:  # сбой тоже фиксируем
        status.update({"status": "error", "error": f"{type(e).__name__}: {e}"})
        raise
    finally:
        status["finished_utc"] = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
        status["queue_total"] = _queue_count()
        _write_status(status)
        with open(os.path.join(os.getenv("XGB_DATA", "data"), "runs.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps(status, ensure_ascii=False) + "\n")


def run_english() -> dict:
    """Английские источники (ленты, без браузера). Любой сбой здесь не мешает сбору MQL5."""
    if os.getenv("XGB_EN", "1") == "0":
        return {"en_queued": 0, "en_dropped": 0}
    queued = dropped = 0
    try:
        for it in collect_en(load_seen_urls()):
            art = {"url": it["url"], "title": it["title"], "published_year": it["published_year"],
                   "text": it.get("summary", "")}
            if it["queue"]:
                save_candidate(art)
                queued += 1
                print(f"  [EN В ОЧЕРЕДЬ] {it['source']} | {art['published_year']} | {art['title'][:70]} | {art['url']}")
            else:
                log_rejected(art, "en:" + str(it["reason"]))
                dropped += 1
            append_seen_url(art["url"])
    except Exception as e:
        print(f"[EN] сбой английских источников: {type(e).__name__}: {e}")
    print(f"Английские источники: в очередь {queued}, отсеяно {dropped}")
    return {"en_queued": queued, "en_dropped": dropped}


def _run_inner() -> dict:
    en = run_english()
    print("Сбор статей MQL5 и предварительный отбор")
    articles, next_cursor = collect_batch()
    print(f"Собрано статей: {len(articles)}")
    kept = 0
    for art in articles:
        reason = prefilter(art)
        if reason:
            log_rejected(art, reason)
            print(f"  [ОТСЕЯНА: {reason}] {art['published_year']} | {art['title'][:70]} | {stats(art)} | {art['url']}")
        else:
            save_candidate(art)
            kept += 1
            print(f"  [В ОЧЕРЕДЬ] {art['published_year']} | {art['title'][:70]} | {stats(art)} | {art['url']}")
        append_seen_url(art["url"])
    # Курсор двигается всегда: от модели он не зависит.
    save_cursor(next_cursor)
    print(f"Отсеяно фильтром 1: {len(articles) - kept}, в очередь: {kept}. Курсор сохранён: {next_cursor}")
    forward = sum(1 for a in articles if a.get("pass") == "forward")
    print(f"Из них вперёд (новые после начала сбора): {forward}, вглубь: {len(articles) - forward}")
    return {**en, "collected": len(articles), "forward": forward, "dropped_by_filter1": len(articles) - kept,
            "queued": kept, "blocked": bool(next_cursor.get("blocked_utc")), "cursor": next_cursor}


if __name__ == "__main__":
    run()
