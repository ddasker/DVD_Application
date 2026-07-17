"""
DVD/Blu-ray Tracker
A tiny local Flask app backed by SQLite, with a browser-camera barcode scanner
for fast adds, a barcode -> product-title lookup via the free UPCitemdb API,
and (optionally, if you've added a free OMDb API key) automatic movie
metadata -- year, genre, director -- filled in from that title.

Run:
    pip install -r requirements.txt
    python app.py
Then open http://localhost:5000 in a browser (Chrome/Safari on your phone or
laptop both work fine as long as you allow camera access).
"""

import os
import re
import sqlite3
import urllib.request
import urllib.error
import urllib.parse
import json

from flask import Flask, g, jsonify, request, render_template

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "collection.db")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

app = Flask(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS discs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    format TEXT NOT NULL DEFAULT 'DVD',
    year INTEGER,
    genre TEXT,
    director TEXT,
    location TEXT,
    barcode TEXT,
    watched INTEGER NOT NULL DEFAULT 0,
    rating INTEGER,
    notes TEXT,
    added_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


# --------------------------------------------------------------- config ----

def load_config():
    """
    Reads config.json for an OMDb API key (used to fill in movie metadata --
    year, genre, director -- after a barcode lookup). Creates a blank
    template on first run so there's an obvious place to paste a key.
    An OMDB_API_KEY environment variable, if set, takes precedence.
    """
    if not os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "w") as f:
            json.dump({"omdb_api_key": ""}, f, indent=2)
        return {"omdb_api_key": ""}
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {"omdb_api_key": ""}


def get_omdb_api_key():
    env_key = os.environ.get("OMDB_API_KEY", "").strip()
    if env_key:
        return env_key
    return (load_config().get("omdb_api_key") or "").strip()


# ---------------------------------------------------------------- pages ----

@app.route("/")
def index():
    return render_template("index.html")


# ------------------------------------------------------------- API: CRUD ---

@app.route("/api/discs", methods=["GET"])
def list_discs():
    db = get_db()
    q = request.args.get("q", "").strip()
    fmt = request.args.get("format", "").strip()
    watched = request.args.get("watched", "").strip()

    sql = "SELECT * FROM discs WHERE 1=1"
    params = []

    if q:
        sql += " AND (title LIKE ? OR genre LIKE ? OR director LIKE ? OR location LIKE ?)"
        like = f"%{q}%"
        params += [like, like, like, like]

    if fmt:
        sql += " AND format = ?"
        params.append(fmt)

    if watched in ("0", "1"):
        sql += " AND watched = ?"
        params.append(int(watched))

    sql += " ORDER BY title COLLATE NOCASE ASC"

    rows = db.execute(sql, params).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/discs/<int:disc_id>", methods=["GET"])
def get_disc(disc_id):
    db = get_db()
    row = db.execute("SELECT * FROM discs WHERE id = ?", (disc_id,)).fetchone()
    if row is None:
        return jsonify({"error": "not found"}), 404
    return jsonify(dict(row))


@app.route("/api/discs", methods=["POST"])
def add_disc():
    data = request.get_json(force=True) or {}
    title = (data.get("title") or "").strip()
    if not title:
        return jsonify({"error": "title is required"}), 400

    db = get_db()
    cur = db.execute(
        """INSERT INTO discs
           (title, format, year, genre, director, location, barcode, watched, rating, notes)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            title,
            data.get("format") or "DVD",
            data.get("year") or None,
            data.get("genre") or None,
            data.get("director") or None,
            data.get("location") or None,
            data.get("barcode") or None,
            1 if data.get("watched") else 0,
            data.get("rating") or None,
            data.get("notes") or None,
        ),
    )
    db.commit()
    row = db.execute("SELECT * FROM discs WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route("/api/discs/<int:disc_id>", methods=["PUT"])
def update_disc(disc_id):
    db = get_db()
    existing = db.execute("SELECT * FROM discs WHERE id = ?", (disc_id,)).fetchone()
    if existing is None:
        return jsonify({"error": "not found"}), 404

    data = request.get_json(force=True) or {}
    fields = ["title", "format", "year", "genre", "director", "location", "barcode", "watched", "rating", "notes"]
    updates = {}
    for f in fields:
        if f in data:
            updates[f] = data[f]

    if "watched" in updates:
        updates["watched"] = 1 if updates["watched"] else 0

    if not updates:
        return jsonify(dict(existing))

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    params = list(updates.values()) + [disc_id]
    db.execute(f"UPDATE discs SET {set_clause} WHERE id = ?", params)
    db.commit()

    row = db.execute("SELECT * FROM discs WHERE id = ?", (disc_id,)).fetchone()
    return jsonify(dict(row))


@app.route("/api/discs/<int:disc_id>", methods=["DELETE"])
def delete_disc(disc_id):
    db = get_db()
    db.execute("DELETE FROM discs WHERE id = ?", (disc_id,))
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/stats", methods=["GET"])
def stats():
    db = get_db()
    total = db.execute("SELECT COUNT(*) c FROM discs").fetchone()["c"]
    watched = db.execute("SELECT COUNT(*) c FROM discs WHERE watched = 1").fetchone()["c"]
    by_format = db.execute("SELECT format, COUNT(*) c FROM discs GROUP BY format").fetchall()
    return jsonify({
        "total": total,
        "watched": watched,
        "unwatched": total - watched,
        "by_format": {r["format"]: r["c"] for r in by_format},
    })


# --------------------------------------------------- API: barcode lookup ---

# Packaging/edition noise commonly found in retail disc titles, which we
# strip out before using the title to search a movie database. Longest
# phrases first so e.g. "4k ultra hd" gets removed before "4k" would.
_TITLE_NOISE_WORDS = sorted([
    "4k ultra hd", "4k uhd", "ultra hd", "uhd", "4k",
    "blu-ray + dvd + digital", "blu-ray + dvd", "blu ray + dvd",
    "blu-ray", "blu ray", "bluray", "dvd + digital", "dvd",
    "digital copy", "digital hd", "digital code", "digital",
    "steelbook", "widescreen", "full screen", "fullscreen",
    "collector's edition", "collectors edition", "special edition",
    "anniversary edition", "extended edition", "unrated edition",
    "director's cut", "directors cut", "combo pack", "box set", "boxset",
    "region free", "exclusive", "2-disc", "3-disc", "2 disc", "3 disc",
    "disc set", "single disc",
], key=len, reverse=True)


def clean_title_for_movie_search(raw_title):
    """
    Retail/UPC titles look like "The Matrix (Blu-ray + DVD) [1999]" -- strip
    the packaging/edition noise so what's left is a clean search term for a
    movie database lookup.
    """
    t = raw_title
    t = re.sub(r"\([^)]*\)", " ", t)
    t = re.sub(r"\[[^\]]*\]", " ", t)
    for phrase in _TITLE_NOISE_WORDS:
        t = re.sub(re.escape(phrase), " ", t, flags=re.IGNORECASE)
    t = re.sub(r"\s{2,}", " ", t).strip(" -:–—")
    return t or raw_title


def extract_year_hint(raw_title):
    m = re.search(r"(19|20)\d{2}", raw_title)
    return m.group(0) if m else None


def parse_omdb_year(y):
    if not y:
        return None
    m = re.search(r"\d{4}", y)
    return int(m.group(0)) if m else None


def omdb_lookup(title, api_key, year_hint=None):
    """
    Queries OMDb (omdbapi.com) for movie metadata by title. Tries a couple
    of variations (with/without year hint, movie vs. no type restriction)
    since retail titles don't always match exactly. Returns the OMDb JSON
    dict on a hit, or None if nothing matched / the service is unreachable.
    """
    attempts = []
    if year_hint:
        attempts.append({"t": title, "y": year_hint, "type": "movie"})
    attempts.append({"t": title, "type": "movie"})
    attempts.append({"t": title})

    for params in attempts:
        params["apikey"] = api_key
        url = "https://www.omdbapi.com/?" + urllib.parse.urlencode(params)
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            return None
        if data.get("Response") == "True":
            return data
    return None


@app.route("/api/lookup/<barcode>", methods=["GET"])
def lookup_barcode(barcode):
    """
    Look up a scanned/typed UPC/EAN barcode:
      1. Product title + packaging format via the free UPCitemdb trial API.
      2. If an OMDb API key is configured (see config.json), use the cleaned
         title to also pull year, genre, and director from OMDb.
    Both are best-effort -- results only ever *prefill* the add form, and
    the user can always edit them.
    """
    barcode = "".join(ch for ch in barcode if ch.isdigit())
    if not barcode:
        return jsonify({"error": "invalid barcode"}), 400

    url = f"https://api.upcitemdb.com/prod/trial/lookup?upc={barcode}"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return jsonify({"found": False, "barcode": barcode, "reason": "lookup service unavailable"})

    items = payload.get("items") or []
    if not items:
        return jsonify({"found": False, "barcode": barcode})

    item = items[0]
    title = item.get("title") or ""
    # UPCitemdb titles for movies are often like "Movie Name (Blu-ray) [2019]"
    # Strip common disc-format / packaging noise so it drops cleanly into the
    # title field; the raw title is still returned for reference.
    guessed_format = "DVD"
    lowered = title.lower()
    if "4k" in lowered or "uhd" in lowered:
        guessed_format = "4K UHD"
    elif "blu-ray" in lowered or "bluray" in lowered or "blu ray" in lowered:
        guessed_format = "Blu-ray"

    result = {
        "found": True,
        "barcode": barcode,
        "raw_title": title,
        "guessed_title": title,
        "guessed_format": guessed_format,
        "brand": item.get("brand"),
        "category": item.get("category"),
        "images": item.get("images", [])[:1],
        "metadata_source": None,
        "year": None,
        "genre": None,
        "director": None,
        "plot": None,
        "imdb_rating": None,
    }

    api_key = get_omdb_api_key()
    if title and api_key:
        search_title = clean_title_for_movie_search(title)
        year_hint = extract_year_hint(title)
        omdb_data = omdb_lookup(search_title, api_key, year_hint)
        if omdb_data:
            result["guessed_title"] = omdb_data.get("Title") or search_title
            result["year"] = parse_omdb_year(omdb_data.get("Year"))
            genre = omdb_data.get("Genre")
            result["genre"] = genre if genre and genre != "N/A" else None
            director = omdb_data.get("Director")
            result["director"] = director if director and director != "N/A" else None
            plot = omdb_data.get("Plot")
            result["plot"] = plot if plot and plot != "N/A" else None
            rating = omdb_data.get("imdbRating")
            result["imdb_rating"] = rating if rating and rating != "N/A" else None
            result["metadata_source"] = "omdb"
        else:
            result["guessed_title"] = search_title
            result["metadata_source"] = "omdb_no_match"
    elif title and not api_key:
        result["guessed_title"] = clean_title_for_movie_search(title)
        result["metadata_source"] = "no_api_key"

    return jsonify(result)


if __name__ == "__main__":
    init_db()
    load_config()
    app.run(host="0.0.0.0", port=5020, debug=True)
else:
    init_db()
    load_config()
