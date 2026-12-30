import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

from server import (
    FEED_URL,
    fetch_conflict_news,
    parse_feed,
    write_conflict_news_cache,
    write_news_cache,
)


def fetch_news():
    request = urllib.request.Request(
        FEED_URL,
        headers={
            "Accept": "application/rss+xml, application/xml, text/xml",
            "User-Agent": "LineaVerdeNews/1.0 (official RSS headlines and links)",
        },
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                if response.status < 200 or response.status >= 300:
                    raise urllib.error.HTTPError(
                        FEED_URL,
                        response.status,
                        "Feed non disponibile",
                        response.headers,
                        None,
                    )
                content = response.read(2_000_001)
            if len(content) > 2_000_000:
                raise ValueError("Il feed RSS supera la dimensione massima consentita.")
            items = parse_feed(content)
            if not items:
                raise ValueError("Il feed RSS non contiene notizie valide.")
            return items
        except urllib.error.HTTPError as error:
            if error.code < 500 or attempt == 2:
                raise
            print(f"Feed HTTP {error.code}; nuovo tentativo tra {2 ** attempt} secondi.")
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            if attempt == 2:
                raise
            print(f"Feed non raggiungibile ({error}); nuovo tentativo tra {2 ** attempt} secondi.")
        time.sleep(2 ** attempt)

    raise RuntimeError("Impossibile aggiornare la cache delle notizie.")


if __name__ == "__main__":
    completed_refreshes = 0
    failures = []
    try:
        news_items = fetch_news()
        if write_news_cache(news_items):
            print(f"Cache Aeronautica aggiornata con {len(news_items)} notizie.")
        else:
            print(f"Cache Aeronautica già aggiornata: {len(news_items)} notizie.")
        completed_refreshes += 1
    except (OSError, ValueError, ET.ParseError) as error:
        failures.append(f"Aeronautica: {type(error).__name__}: {error}")

    try:
        conflict_items, feed_errors = fetch_conflict_news()
        if write_conflict_news_cache(conflict_items):
            print(f"Cache ONU aggiornata con {len(conflict_items)} notizie.")
        else:
            print(f"Cache ONU già aggiornata: {len(conflict_items)} notizie.")
        completed_refreshes += 1
        if feed_errors:
            failures.append(f"Alcuni feed ONU non disponibili: {feed_errors}")
    except (OSError, ValueError, RuntimeError, ET.ParseError) as error:
        failures.append(f"ONU: {type(error).__name__}: {error}")

    for failure in failures:
        print(f"Avviso: {failure}")
    if not completed_refreshes:
        raise SystemExit("Nessuna cache notizie è stata aggiornata.")
