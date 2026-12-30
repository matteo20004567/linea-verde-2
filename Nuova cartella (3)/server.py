import base64
import binascii
import hashlib
import hmac
import json
import os
import random
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from contextlib import closing
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.cookies import CookieError, SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
FEED_URL = "https://www.aeronautica.difesa.it/news/feed/"
POLL_INTERVAL_SECONDS = 15 * 60
MAX_NEWS_ITEMS = 30
QUIZ_FILE = ROOT / "quiz_questions.json"
SITE_DATA_FILE = ROOT / "site_data.sqlite3"
DAILY_QUIZ_SIZE = 20
MIN_QUESTION_COUNT = DAILY_QUIZ_SIZE + 1
MAX_QUESTION_COUNT = 500
MAX_REQUEST_BYTES = 500_000
MAX_POST_REQUEST_BYTES = 3_000_000
MAX_PUBLISH_IMAGE_BYTES = 2 * 1024 * 1024
PUBLISH_CATEGORIES = {"Notizia", "Storia", "Iniziativa", "Fotogallery"}
PUBLISH_IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
STAFF_SESSION_COOKIE = "linea_verde_staff"
STAFF_SESSION_TTL_SECONDS = 8 * 60 * 60
LOGIN_FAILURE_WINDOW_SECONDS = 5 * 60
LOGIN_MAX_FAILURES = 10
REPORT_WINDOW_SECONDS = 60 * 60
REPORT_MAX_SUBMISSIONS = 5
REPORT_MAX_LENGTH = 3000
VISITED_PAGE_ROUTES = {"/", "/index.html", "/notizia.html", "/segnala.html"}

ARTICLE_SUMMARIES = {
    "b13aedea5627ee70": (
        "A Pisa, presso il Sacrario dei Caduti di Kindu, si è ricordato il 65° "
        "anniversario della morte dei tredici aviatori della 46ª Aerobrigata. "
        "Persero la vita in Congo nel 1961 durante una missione a sostegno "
        "dell’operazione delle Nazioni Unite.\n\n"
        "La commemorazione ha riunito rappresentanti delle istituzioni, militari "
        "e familiari. Il ricordo dei due equipaggi è stato anche occasione per "
        "riflettere sul servizio, sul dovere e sulla trasmissione della memoria "
        "alle nuove generazioni."
    ),
    "1a60c91c6a6acd13": (
        "Il 27 e 28 ottobre l’aviosuperficie di Campochiaro, in Molise, ha ospitato "
        "SATER 1-26, un’esercitazione dedicata alla ricerca e al soccorso. Le "
        "attività hanno simulato emergenze in un ambiente montano e hanno coinvolto "
        "personale militare e squadre di soccorso civile.\n\n"
        "Il coordinamento è stato organizzato dal Rescue Coordination Centre "
        "dell’Aeronautica Militare insieme al Soccorso Alpino e Speleologico. "
        "Hanno partecipato elicotteri e specialisti di diverse Forze Armate e "
        "Corpi dello Stato, tra cui Esercito, Marina, Carabinieri, Guardia di "
        "Finanza, Polizia di Stato e Guardia Costiera.\n\n"
        "La Protezione Civile e la Croce Rossa hanno contribuito alle attività "
        "con squadre specializzate, unità cinofile e droni. L’esercitazione è "
        "servita a provare il coordinamento tra organizzazioni diverse e a "
        "confrontare procedure di soccorso in uno scenario montano."
    ),
    "d52677d170a0d1de": (
        "L’Aeronautica Militare ha annunciato un avvicendamento alla guida del "
        "Servizio di Commissariato e Amministrazione. Il feed non riporta i nomi "
        "delle persone coinvolte né altri dettagli sul passaggio di consegne."
    ),
    "55a71cf08941c9b1": (
        "La notizia segnala il decollo rapido di Eurofighter del 4° Stormo in "
        "seguito a una segnalazione di possibile minaccia su un volo civile. "
        "Il feed non fornisce ulteriori dettagli sull’intervento."
    ),
    "906008cc97515335": (
        "Due Eurofighter del 4° Stormo sono partiti dalla base di Grosseto per "
        "raggiungere un aereo civile diretto a Roma dopo una segnalazione di "
        "possibile pericolo a bordo. I caccia hanno affiancato il velivolo fino "
        "all’aeroporto di destinazione, dove è atterrato senza problemi.\n\n"
        "L’intervento si inserisce nel servizio di sorveglianza dello spazio aereo, "
        "che mantiene equipaggi pronti a reagire in coordinamento con gli altri "
        "organismi preposti alla sicurezza."
    ),
    "6097fe497dd75f58": (
        "È stato annunciato un avvicendamento nell’incarico di vertice del Ruolo "
        "delle Armi dell’Aeronautica Militare. Il feed non specifica chi lascia "
        "l’incarico o chi lo assume."
    ),
    "ce90b8328573670d": (
        "Il 15° Stormo è intervenuto di notte sul Monte Camicia per soccorrere "
        "un alpinista rimasto ferito. Il titolo segnala l’intervento, ma il feed "
        "non descrive le modalità del recupero."
    ),
    "9a27ebc3e096d1b8": (
        "La 46ª Brigata Aerea e la Brigata Folgore hanno svolto un’attività "
        "addestrativa congiunta dedicata agli aviolanci con sistema JPADS. "
        "L’iniziativa mette in relazione le competenze di chi opera con il "
        "trasporto aereo e quelle della componente paracadutista."
    ),
    "28c920021509de92": (
        "L’Aeronautica Militare ha comunicato un cambio alla guida del proprio "
        "Centro Cinofili. Il feed non indica il nome del nuovo responsabile o "
        "ulteriori informazioni sull’avvicendamento."
    ),
    "a0c15b113f2900c1": (
        "Durante le celebrazioni del 4 novembre al Quirinale sono state consegnate "
        "all’Aeronautica Militare le insegne dell’Ordine Militare d’Italia. "
        "L’annuncio collega il riconoscimento alla Giornata dell’Unità Nazionale "
        "e delle Forze Armate."
    ),
}

news_lock = threading.Lock()
refresh_lock = threading.Lock()
news_state = {
    "items": [],
    "checkedAt": None,
    "updatedAt": None,
    "error": None,
}
staff_sessions = {}
staff_sessions_lock = threading.Lock()
login_failures = {}
login_failures_lock = threading.Lock()
report_submissions = {}
report_submissions_lock = threading.Lock()


def validate_question_bank(value):
    if not isinstance(value, list) or not MIN_QUESTION_COUNT <= len(value) <= MAX_QUESTION_COUNT:
        raise ValueError(f"L’archivio deve contenere da {MIN_QUESTION_COUNT} a {MAX_QUESTION_COUNT} domande.")

    questions = []
    seen = set()
    for index, question in enumerate(value, start=1):
        if not isinstance(question, dict):
            raise ValueError(f"La domanda {index} non è valida.")
        text = question.get("text")
        options = question.get("options")
        answer = question.get("answer")
        note = question.get("note")
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > 300:
            raise ValueError(f"Il testo della domanda {index} deve contenere da 1 a 300 caratteri.")
        normalized_text = text.strip().casefold()
        if normalized_text in seen:
            raise ValueError(f"La domanda {index} è duplicata.")
        seen.add(normalized_text)
        if (
            not isinstance(options, list)
            or len(options) != 3
            or any(not isinstance(option, str) or not option.strip() or len(option.strip()) > 120 for option in options)
        ):
            raise ValueError(f"La domanda {index} deve avere tre risposte da 1 a 120 caratteri.")
        if isinstance(answer, bool) or not isinstance(answer, int) or answer not in range(3):
            raise ValueError(f"La risposta corretta della domanda {index} non è valida.")
        if not isinstance(note, str) or not note.strip() or len(note.strip()) > 500:
            raise ValueError(f"La spiegazione della domanda {index} deve contenere da 1 a 500 caratteri.")
        questions.append({
            "text": text.strip(),
            "options": [option.strip() for option in options],
            "answer": answer,
            "note": note.strip(),
        })
    return questions


def load_question_bank():
    with QUIZ_FILE.open("r", encoding="utf-8") as file:
        return validate_question_bank(json.load(file))


def save_question_bank(questions):
    validated = validate_question_bank(questions)
    temporary_file = QUIZ_FILE.with_suffix(".json.tmp")
    with temporary_file.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(validated, file, ensure_ascii=False, indent=2)
        file.write("\n")
    os.replace(temporary_file, QUIZ_FILE)
    return validated


def daily_quiz(today=None):
    today = today or datetime.now().astimezone().date()
    date_key = today.isoformat()
    questions = sorted(load_question_bank(), key=lambda question: question["text"].casefold())
    start = today.toordinal() % len(questions)
    daily_questions = [
        questions[(start + index) % len(questions)]
        for index in range(DAILY_QUIZ_SIZE)
    ]
    random.Random(date_key).shuffle(daily_questions)
    return {"date": date_key, "questions": daily_questions}


def configured_staff_accounts():
    accounts = {}
    variable_pairs = (
        ("STAFF_OWNER_USERNAME", "STAFF_OWNER_PASSWORD"),
        ("STAFF_ANTONIO_USERNAME", "STAFF_ANTONIO_PASSWORD"),
        ("STAFF_USERNAME", "STAFF_PASSWORD"),
    )
    for username_variable, password_variable in variable_pairs:
        username = os.environ.get(username_variable, "")
        password = os.environ.get(password_variable, "")
        if not username and not password:
            continue
        if not username or len(password) < 12:
            raise ValueError(
                f"Configura {username_variable} e {password_variable}; la password deve avere almeno 12 caratteri."
            )
        if username in accounts:
            raise ValueError("Gli account staff devono avere nomi utente distinti.")
        accounts[username] = password
    return accounts


def connect_site_data():
    connection = sqlite3.connect(SITE_DATA_FILE, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def initialize_site_data():
    with closing(connect_site_data()) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS page_views (
                visit_date TEXT NOT NULL,
                page TEXT NOT NULL,
                views INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (visit_date, page)
            );
            CREATE TABLE IF NOT EXISTS bug_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                page TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'new'
                    CHECK (status IN ('new', 'resolved'))
            );
            CREATE TABLE IF NOT EXISTS staff_logins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                logged_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS published_posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                body TEXT NOT NULL,
                image BLOB,
                image_type TEXT
            );
            """
        )
        connection.commit()


def valid_image_signature(image_type, content):
    signatures = {
        "image/jpeg": content.startswith(b"\xff\xd8\xff"),
        "image/png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/gif": content.startswith((b"GIF87a", b"GIF89a")),
        "image/webp": len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP",
    }
    return signatures.get(image_type, False)


def record_page_view(page):
    visit_date = datetime.now().astimezone().date().isoformat()
    with closing(connect_site_data()) as connection:
        connection.execute(
            """
            INSERT INTO page_views (visit_date, page, views) VALUES (?, ?, 1)
            ON CONFLICT(visit_date, page) DO UPDATE SET views = views + 1
            """,
            (visit_date, page),
        )
        connection.commit()


def record_staff_login(username):
    logged_at = datetime.now().astimezone().isoformat(timespec="seconds")
    with closing(connect_site_data()) as connection:
        connection.execute(
            "INSERT INTO staff_logins (username, logged_at) VALUES (?, ?)",
            (username, logged_at),
        )
        connection.commit()


def staff_overview():
    today = datetime.now().astimezone().date()
    first_day = (today - timedelta(days=13)).isoformat()
    today_key = today.isoformat()
    with closing(connect_site_data()) as connection:
        total_views = connection.execute(
            "SELECT COALESCE(SUM(views), 0) FROM page_views"
        ).fetchone()[0]
        today_views = connection.execute(
            "SELECT COALESCE(SUM(views), 0) FROM page_views WHERE visit_date = ?",
            (today_key,),
        ).fetchone()[0]
        daily_views = connection.execute(
            """
            SELECT visit_date, SUM(views) AS views
            FROM page_views
            WHERE visit_date >= ?
            GROUP BY visit_date
            ORDER BY visit_date DESC
            """,
            (first_day,),
        ).fetchall()
        page_views = connection.execute(
            "SELECT page, SUM(views) AS views FROM page_views GROUP BY page ORDER BY views DESC"
        ).fetchall()
        recent_logins = connection.execute(
            "SELECT username, logged_at FROM staff_logins ORDER BY id DESC LIMIT 25"
        ).fetchall()
        report_counts = connection.execute(
            "SELECT status, COUNT(*) AS count FROM bug_reports GROUP BY status"
        ).fetchall()

    report_totals = {"new": 0, "resolved": 0}
    for row in report_counts:
        report_totals[row["status"]] = row["count"]

    active_sessions = []
    now = time.time()
    with staff_sessions_lock:
        for token, session in list(staff_sessions.items()):
            if session["expires_at"] <= now:
                del staff_sessions[token]
            else:
                active_sessions.append({
                    "username": session["username"],
                    "expiresAt": datetime.fromtimestamp(
                        session["expires_at"]
                    ).astimezone().isoformat(timespec="minutes"),
                })

    return {
        "visits": {
            "total": total_views,
            "today": today_views,
            "daily": [{"date": row["visit_date"], "views": row["views"]} for row in daily_views],
            "pages": [{"page": row["page"], "views": row["views"]} for row in page_views],
        },
        "accounts": sorted(configured_staff_accounts()),
        "activeSessions": active_sessions,
        "recentLogins": [
            {"username": row["username"], "loggedAt": row["logged_at"]}
            for row in recent_logins
        ],
        "reports": report_totals,
    }


def feed_text(element, name):
    child = element.find(name)
    if child is None:
        return ""
    return "".join(child.itertext()).strip()


def published_at(value):
    if not value:
        return None
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return date.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def parse_feed(content):
    root = ET.fromstring(content)
    channel = root.find("./channel")
    if channel is None:
        raise ValueError("Il feed RSS non contiene un canale valido.")

    items = []
    for entry in channel.findall("./item"):
        title = feed_text(entry, "title")
        url = feed_text(entry, "link")
        host = urlsplit(url)
        if (
            not title
            or host.scheme != "https"
            or host.hostname not in {"www.aeronautica.difesa.it", "aeronautica.difesa.it"}
        ):
            continue
        items.append({
            "id": hashlib.sha256(url.encode("utf-8")).hexdigest()[:16],
            "title": title,
            "url": url,
            "publishedAt": published_at(feed_text(entry, "pubDate")),
            "source": "Aeronautica Militare",
        })

    items.sort(key=lambda item: item["publishedAt"] or "", reverse=True)
    return items[:MAX_NEWS_ITEMS]


def refresh_news():
    if not refresh_lock.acquire(blocking=False):
        return
    checked_at = datetime.now(timezone.utc).isoformat()
    try:
        request = urllib.request.Request(
            FEED_URL,
            headers={
                "Accept": "application/rss+xml, application/xml, text/xml",
                "User-Agent": "LineaVerdeNews/1.0 (official RSS headlines and links)",
            },
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            if response.status < 200 or response.status >= 300:
                raise urllib.error.HTTPError(FEED_URL, response.status, "Feed non disponibile", response.headers, None)
            content = response.read(2_000_001)
        if len(content) > 2_000_000:
            raise ValueError("Il feed RSS supera la dimensione massima consentita.")

        items = parse_feed(content)
        with news_lock:
            news_state.update({
                "items": items,
                "checkedAt": checked_at,
                "updatedAt": checked_at,
                "error": None,
            })
        print(f"[feed] Aggiornate {len(items)} notizie alle {checked_at}.", flush=True)
    except Exception as error:
        message = f"{type(error).__name__}: {error}"
        with news_lock:
            news_state["checkedAt"] = checked_at
            news_state["error"] = message
        print(f"[feed] Errore durante l'aggiornamento: {message}", flush=True)
    finally:
        refresh_lock.release()


def refresh_loop():
    while True:
        time.sleep(POLL_INTERVAL_SECONDS)
        refresh_news()


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, format, *args):
        print(f"[http] {format % args}", flush=True)

    def send_json(self, status, payload, headers=None):
        response = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(response)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(response)

    def read_json_body(self, max_bytes=MAX_REQUEST_BYTES):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValueError("Dimensione della richiesta non valida.") from error
        if length <= 0 or length > max_bytes:
            raise ValueError("La richiesta è vuota o supera la dimensione consentita.")
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("Il contenuto della richiesta non è JSON valido.") from error

    def request_has_same_origin(self):
        origin = urlsplit(self.headers.get("Origin", ""))
        host = self.headers.get("Host", "")
        forwarded_proto = self.headers.get("X-Forwarded-Proto", "http").split(",")[0].strip().lower()
        return (
            bool(host)
            and origin.scheme == forwarded_proto
            and origin.netloc.casefold() == host.casefold()
        )

    def staff_session_token(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        morsel = cookie.get(STAFF_SESSION_COOKIE)
        return morsel.value if morsel else None

    def staff_username(self):
        token = self.staff_session_token()
        if not token:
            return None
        now = time.time()
        with staff_sessions_lock:
            session = staff_sessions.get(token)
            if session is None:
                return None
            if session["expires_at"] <= now:
                del staff_sessions[token]
                return None
            return session["username"]

    def staff_is_authenticated(self):
        return self.staff_username() is not None

    def login_is_rate_limited(self):
        client = self.client_address[0]
        now = time.monotonic()
        with login_failures_lock:
            attempts = [
                attempt for attempt in login_failures.get(client, [])
                if now - attempt < LOGIN_FAILURE_WINDOW_SECONDS
            ]
            login_failures[client] = attempts
            return len(attempts) >= LOGIN_MAX_FAILURES

    def record_login_failure(self):
        client = self.client_address[0]
        now = time.monotonic()
        with login_failures_lock:
            attempts = [
                attempt for attempt in login_failures.get(client, [])
                if now - attempt < LOGIN_FAILURE_WINDOW_SECONDS
            ]
            attempts.append(now)
            login_failures[client] = attempts

    def clear_login_failures(self):
        with login_failures_lock:
            login_failures.pop(self.client_address[0], None)

    def register_report_submission(self):
        client = self.client_address[0]
        now = time.monotonic()
        with report_submissions_lock:
            attempts = [
                attempt for attempt in report_submissions.get(client, [])
                if now - attempt < REPORT_WINDOW_SECONDS
            ]
            if len(attempts) >= REPORT_MAX_SUBMISSIONS:
                report_submissions[client] = attempts
                return False
            attempts.append(now)
            report_submissions[client] = attempts
            return True

    def do_GET(self):
        route = urlsplit(self.path).path
        if route == "/":
            self.path = "/index.html"
            route = "/index.html"
        if route in VISITED_PAGE_ROUTES:
            try:
                record_page_view(route)
            except sqlite3.Error as error:
                print(f"[stats] Impossibile registrare la visita: {error}", flush=True)

        if route == "/api/news":
            with news_lock:
                payload = {
                    "items": [
                        {key: item[key] for key in ("id", "title", "publishedAt", "source")}
                        for item in news_state["items"]
                    ],
                    "checkedAt": news_state["checkedAt"],
                    "updatedAt": news_state["updatedAt"],
                    "error": news_state["error"],
                    "pollIntervalSeconds": POLL_INTERVAL_SECONDS,
                }
            response = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            status = 200 if payload["items"] or not payload["error"] else 503
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(response)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(response)
            return

        if route == "/api/quiz":
            try:
                self.send_json(200, daily_quiz())
            except (OSError, ValueError, json.JSONDecodeError) as error:
                print(f"[quiz] Impossibile caricare l’archivio: {error}", flush=True)
                self.send_json(503, {"error": "Il quiz giornaliero non è disponibile."})
            return

        if route == "/api/posts":
            try:
                with closing(connect_site_data()) as connection:
                    posts = connection.execute(
                        """
                        SELECT id, created_at, title, category, body, image IS NOT NULL AS has_image
                        FROM published_posts
                        ORDER BY id DESC LIMIT 100
                        """
                    ).fetchall()
                self.send_json(200, {
                    "posts": [
                        {
                            "id": row["id"],
                            "createdAt": row["created_at"],
                            "title": row["title"],
                            "category": row["category"],
                            "body": row["body"],
                            "hasImage": bool(row["has_image"]),
                        }
                        for row in posts
                    ]
                })
            except sqlite3.Error as error:
                print(f"[posts] Impossibile leggere le pubblicazioni: {error}", flush=True)
                self.send_json(500, {"error": "Le pubblicazioni non sono disponibili; controlla il log del server."})
            return

        if route.startswith("/api/posts/") and route.endswith("/image"):
            post_id_text = route[len("/api/posts/"):-len("/image")].rstrip("/")
            if not post_id_text.isdigit() or len(post_id_text) > 18:
                self.send_json(404, {"error": "Immagine non trovata."})
                return
            try:
                with closing(connect_site_data()) as connection:
                    image = connection.execute(
                        "SELECT image, image_type FROM published_posts WHERE id = ?",
                        (int(post_id_text),),
                    ).fetchone()
                if image is None or image["image"] is None:
                    self.send_json(404, {"error": "Immagine non trovata."})
                    return
                self.send_response(200)
                self.send_header("Content-Type", image["image_type"])
                self.send_header("Content-Length", str(len(image["image"])))
                self.send_header("Cache-Control", "public, max-age=3600")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(image["image"])
            except sqlite3.Error as error:
                print(f"[posts] Impossibile leggere un’immagine pubblicata: {error}", flush=True)
                self.send_json(500, {"error": "Immagine non disponibile; controlla il log del server."})
            return

        if route == "/api/staff/session":
            username = self.staff_username()
            self.send_json(200, {"authenticated": username is not None, "username": username})
            return

        if route == "/api/staff/questions":
            if not self.staff_is_authenticated():
                self.send_json(401, {"error": "Accesso staff richiesto."})
                return
            try:
                self.send_json(200, {"questions": load_question_bank()})
            except (OSError, ValueError, json.JSONDecodeError) as error:
                print(f"[quiz] Impossibile leggere l’archivio staff: {error}", flush=True)
                self.send_json(500, {"error": "Archivio quiz non leggibile; controlla il log del server."})
            return

        if route == "/api/staff/overview":
            if not self.staff_is_authenticated():
                self.send_json(401, {"error": "Accesso staff richiesto."})
                return
            try:
                self.send_json(200, staff_overview())
            except (OSError, sqlite3.Error, ValueError) as error:
                print(f"[staff] Impossibile caricare il riepilogo: {error}", flush=True)
                self.send_json(500, {"error": "Riepilogo staff non disponibile; controlla il log del server."})
            return

        if route == "/api/staff/reports":
            if not self.staff_is_authenticated():
                self.send_json(401, {"error": "Accesso staff richiesto."})
                return
            try:
                with closing(connect_site_data()) as connection:
                    reports = connection.execute(
                        """
                        SELECT id, created_at, page, description, status
                        FROM bug_reports ORDER BY id DESC LIMIT 200
                        """
                    ).fetchall()
                self.send_json(200, {
                    "reports": [
                        {
                            "id": row["id"],
                            "createdAt": row["created_at"],
                            "page": row["page"],
                            "description": row["description"],
                            "status": row["status"],
                        }
                        for row in reports
                    ]
                })
            except sqlite3.Error as error:
                print(f"[staff] Impossibile leggere le segnalazioni: {error}", flush=True)
                self.send_json(500, {"error": "Segnalazioni non disponibili; controlla il log del server."})
            return

        requested_path = Path(self.translate_path(self.path)).resolve()
        protected_paths = {
            QUIZ_FILE.resolve(),
            SITE_DATA_FILE.resolve(),
            Path(str(SITE_DATA_FILE) + "-wal").resolve(),
            Path(str(SITE_DATA_FILE) + "-shm").resolve(),
            Path(str(SITE_DATA_FILE) + "-journal").resolve(),
        }
        try:
            relative_path = requested_path.relative_to(ROOT.resolve())
            hidden_path = any(part.startswith(".") for part in relative_path.parts)
        except ValueError:
            hidden_path = True
        private_suffixes = {
            ".db", ".ini", ".json", ".py", ".pyc", ".sqlite", ".sqlite3",
            ".toml", ".yaml", ".yml",
        }
        if (
            hidden_path
            or requested_path in protected_paths
            or requested_path.suffix.casefold() in private_suffixes
        ):
            self.send_error(404, "File non trovato.")
            return

        if route.startswith("/api/news/"):
            article_id = route[len("/api/news/"):]
            with news_lock:
                item = next((entry for entry in news_state["items"] if entry["id"] == article_id), None)
                payload = (
                    {
                        **{key: item[key] for key in ("id", "title", "publishedAt", "source")},
                        "summary": ARTICLE_SUMMARIES.get(item["id"]),
                    }
                    if item else {"error": "Notizia non trovata."}
                )
            response = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200 if item else 404)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(response)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(response)
            return

        if route.startswith("/api/"):
            self.send_error(404, "Endpoint non trovato.")
            return

        super().do_GET()

    def do_POST(self):
        route = urlsplit(self.path).path
        if route == "/api/staff/posts":
            if not self.staff_is_authenticated():
                self.send_json(401, {"error": "Accesso staff richiesto."})
                return
            if not self.request_has_same_origin():
                self.send_json(403, {"error": "Richiesta non autorizzata."})
                return
            try:
                payload = self.read_json_body(MAX_POST_REQUEST_BYTES)
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
                return

            title = payload.get("title") if isinstance(payload, dict) else None
            category = payload.get("category") if isinstance(payload, dict) else None
            body = payload.get("body") if isinstance(payload, dict) else None
            image_data_url = payload.get("image") if isinstance(payload, dict) else None
            if not isinstance(title, str) or not title.strip() or len(title.strip()) > 90:
                self.send_json(400, {"error": "Il titolo è obbligatorio (massimo 90 caratteri)."})
                return
            if not isinstance(category, str) or category not in PUBLISH_CATEGORIES:
                self.send_json(400, {"error": "Sezione di pubblicazione non valida."})
                return
            if not isinstance(body, str) or not body.strip() or len(body.strip()) > 700:
                self.send_json(400, {"error": "Il testo è obbligatorio (massimo 700 caratteri)."})
                return

            image = None
            image_type = None
            if image_data_url not in (None, ""):
                if not isinstance(image_data_url, str) or len(image_data_url) > 3_000_000:
                    self.send_json(400, {"error": "La foto non è valida o supera la dimensione consentita."})
                    return
                header, separator, encoded_image = image_data_url.partition(",")
                image_type = header[5:-7] if header.startswith("data:") and header.endswith(";base64") else ""
                if not separator or image_type not in PUBLISH_IMAGE_TYPES:
                    self.send_json(400, {"error": "La foto deve essere JPEG, PNG, GIF o WebP."})
                    return
                try:
                    image = base64.b64decode(encoded_image, validate=True)
                except (binascii.Error, ValueError):
                    self.send_json(400, {"error": "Il file immagine non è valido."})
                    return
                if (
                    not image
                    or len(image) > MAX_PUBLISH_IMAGE_BYTES
                    or not valid_image_signature(image_type, image)
                ):
                    self.send_json(400, {"error": "La foto non è valida o supera i 2 MB."})
                    return

            created_at = datetime.now().astimezone().isoformat(timespec="seconds")
            try:
                with closing(connect_site_data()) as connection:
                    cursor = connection.execute(
                        """
                        INSERT INTO published_posts
                            (created_at, title, category, body, image, image_type)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (created_at, title.strip(), category, body.strip(), image, image_type),
                    )
                    connection.commit()
                    post_id = cursor.lastrowid
            except sqlite3.Error as error:
                print(f"[posts] Impossibile salvare la pubblicazione: {error}", flush=True)
                self.send_json(500, {"error": "Pubblicazione non salvata; controlla il log del server."})
                return
            self.send_json(201, {"created": True, "id": post_id, "createdAt": created_at})
            return

        if route == "/api/reports":
            if not self.request_has_same_origin():
                self.send_json(403, {"error": "Richiesta non autorizzata."})
                return
            if not self.register_report_submission():
                self.send_json(429, {"error": "Hai inviato troppe segnalazioni; riprova più tardi."})
                return
            try:
                payload = self.read_json_body()
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
                return
            description = payload.get("description") if isinstance(payload, dict) else None
            page = payload.get("page") if isinstance(payload, dict) else None
            if (
                not isinstance(description, str)
                or not description.strip()
                or len(description.strip()) > REPORT_MAX_LENGTH
            ):
                self.send_json(
                    400,
                    {"error": f"Descrivi il problema (massimo {REPORT_MAX_LENGTH} caratteri)."},
                )
                return
            if not isinstance(page, str) or page not in VISITED_PAGE_ROUTES:
                page = "/"
            try:
                with closing(connect_site_data()) as connection:
                    cursor = connection.execute(
                        """
                        INSERT INTO bug_reports (created_at, page, description)
                        VALUES (?, ?, ?)
                        """,
                        (
                            datetime.now().astimezone().isoformat(timespec="seconds"),
                            page,
                            description.strip(),
                        ),
                    )
                    connection.commit()
                    report_id = cursor.lastrowid
            except sqlite3.Error as error:
                print(f"[reports] Impossibile salvare la segnalazione: {error}", flush=True)
                self.send_json(500, {"error": "Segnalazione non salvata; riprova più tardi."})
                return
            self.send_json(201, {"created": True, "id": report_id})
            return

        if route == "/api/staff/login":
            if not self.request_has_same_origin():
                self.send_json(403, {"error": "Richiesta non autorizzata."})
                return
            if self.login_is_rate_limited():
                self.send_json(429, {"error": "Troppi tentativi; riprova tra qualche minuto."})
                return
            try:
                staff_accounts = configured_staff_accounts()
            except ValueError as error:
                self.send_json(503, {"error": str(error)})
                return
            if not staff_accounts:
                self.send_json(
                    503,
                    {
                        "error": (
                            "Configura le credenziali staff sul server: "
                            "STAFF_OWNER_USERNAME/PASSWORD e STAFF_ANTONIO_USERNAME/PASSWORD."
                        )
                    },
                )
                return
            try:
                credentials = self.read_json_body()
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
                return
            username = credentials.get("username") if isinstance(credentials, dict) else None
            password = credentials.get("password") if isinstance(credentials, dict) else None
            valid = False
            if isinstance(username, str) and isinstance(password, str):
                for configured_username, configured_password in staff_accounts.items():
                    username_matches = hmac.compare_digest(
                        username.encode("utf-8"), configured_username.encode("utf-8")
                    )
                    password_matches = hmac.compare_digest(
                        password.encode("utf-8"), configured_password.encode("utf-8")
                    )
                    valid = valid or (username_matches and password_matches)
            if not valid:
                self.record_login_failure()
                self.send_json(401, {"error": "Credenziali non valide."})
                return

            try:
                record_staff_login(username)
            except sqlite3.Error as error:
                print(f"[staff] Impossibile registrare l’accesso: {error}", flush=True)
                self.send_json(500, {"error": "Accesso non completato; controlla il log del server."})
                return
            self.clear_login_failures()
            token = secrets.token_urlsafe(32)
            with staff_sessions_lock:
                staff_sessions[token] = {
                    "expires_at": time.time() + STAFF_SESSION_TTL_SECONDS,
                    "username": username,
                }
            cookie = (
                f"{STAFF_SESSION_COOKIE}={token}; Path=/; HttpOnly; "
                f"SameSite=Strict; Max-Age={STAFF_SESSION_TTL_SECONDS}"
            )
            if os.environ.get("STAFF_COOKIE_SECURE") == "1":
                cookie += "; Secure"
            self.send_json(200, {"authenticated": True, "username": username}, {"Set-Cookie": cookie})
            return

        if route == "/api/staff/logout":
            if not self.request_has_same_origin():
                self.send_json(403, {"error": "Richiesta non autorizzata."})
                return
            token = self.staff_session_token()
            if token:
                with staff_sessions_lock:
                    staff_sessions.pop(token, None)
            self.send_json(
                200,
                {"authenticated": False},
                {"Set-Cookie": f"{STAFF_SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"},
            )
            return

        if route.startswith("/api/"):
            self.send_json(404, {"error": "Endpoint non trovato."})
            return
        self.send_error(404, "Endpoint non trovato.")

    def do_PUT(self):
        route = urlsplit(self.path).path
        report_prefix = "/api/staff/reports/"
        if route.startswith(report_prefix):
            report_id_text = route[len(report_prefix):]
            if not report_id_text.isdigit() or len(report_id_text) > 18:
                self.send_json(404, {"error": "Segnalazione non trovata."})
                return
            if not self.staff_is_authenticated():
                self.send_json(401, {"error": "Accesso staff richiesto."})
                return
            if not self.request_has_same_origin():
                self.send_json(403, {"error": "Richiesta non autorizzata."})
                return
            try:
                payload = self.read_json_body()
                if not isinstance(payload, dict) or payload.get("status") != "resolved":
                    raise ValueError("Stato della segnalazione non valido.")
                with closing(connect_site_data()) as connection:
                    cursor = connection.execute(
                        "UPDATE bug_reports SET status = 'resolved' WHERE id = ?",
                        (int(report_id_text),),
                    )
                    connection.commit()
                if not cursor.rowcount:
                    self.send_json(404, {"error": "Segnalazione non trovata."})
                    return
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
                return
            except sqlite3.Error as error:
                print(f"[staff] Impossibile aggiornare la segnalazione: {error}", flush=True)
                self.send_json(500, {"error": "Segnalazione non aggiornata; controlla il log del server."})
                return
            self.send_json(200, {"updated": True})
            return

        if route != "/api/staff/questions":
            self.send_json(404, {"error": "Endpoint non trovato."})
            return
        if not self.staff_is_authenticated():
            self.send_json(401, {"error": "Accesso staff richiesto."})
            return
        if not self.request_has_same_origin():
            self.send_json(403, {"error": "Richiesta non autorizzata."})
            return
        try:
            payload = self.read_json_body()
            if not isinstance(payload, dict) or "questions" not in payload:
                raise ValueError("Manca l’elenco delle domande.")
            questions = save_question_bank(payload["questions"])
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
            return
        except OSError as error:
            print(f"[quiz] Impossibile salvare l’archivio: {error}", flush=True)
            self.send_json(500, {"error": "Non è stato possibile salvare l’archivio quiz."})
            return
        self.send_json(200, {"saved": len(questions)})


def main():
    load_question_bank()
    initialize_site_data()
    refresh_news()
    threading.Thread(target=refresh_loop, daemon=True).start()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Sito e feed attivi su http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer arrestato.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
