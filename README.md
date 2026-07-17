# DVD / Blu-ray Tracker

A tiny local web app for cataloging your DVD, Blu-ray, and 4K UHD collection,
with a phone/laptop-camera barcode scanner to speed up adding discs.

## How it works

- **Backend:** Flask + SQLite (`collection.db`, created automatically on first run).
- **Frontend:** a single HTML page (no build step) that talks to the backend over a small JSON API.
- **Barcode scanning:** happens in the browser using your device's camera (via the `html5-qrcode` library, loaded from a CDN) — no app install needed. You can also just type/paste a barcode number into the Barcode field and click **Look up** (or press Enter) instead of scanning.
- **Auto-fill on scan:** scanned/typed barcodes are looked up against the free [UPCitemdb](https://www.upcitemdb.com/) trial API to guess a title and format. This is best-effort — coverage isn't perfect, so always double check what gets filled in. The trial API has a small daily request cap; if you hit it, just type the title in manually.
- **Movie metadata (year, genre, director):** if you add a free [OMDb](https://www.omdbapi.com/) API key (see below), the app also looks up the cleaned-up title against OMDb and fills those fields in automatically, along with a short plot summary in Notes if it's empty. Without a key, only title/format get filled in from the barcode.

## Setup

```bash
cd dvd_tracker
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

(The virtual environment keeps Flask isolated from your system Python — on macOS, `pip install` without one will fail with an "externally-managed-environment" error.)

Then open **http://localhost:5020** in a browser.

Next time you want to run the app, you only need:

```bash
cd dvd_tracker
source venv/bin/activate
python app.py
```

- On your laptop: works immediately, using your laptop's webcam for scanning.
- On your phone: connect your phone to the same wifi network as the computer running the app, then visit `http://<your-computer's-local-ip>:5020` instead of `localhost`. Camera access in the browser generally requires either `localhost` or HTTPS, so scanning from a phone browser over plain HTTP on your LAN may be blocked by your phone's browser — if that happens, you can still add discs manually, or use a tool like `ngrok` to serve the app over HTTPS for phone-based scanning.

## Getting movie metadata (year, genre, director) to auto-fill

By default, a barcode lookup only fills in title and format — the barcode databases that cover UPCs don't know about genre or director. To get those auto-filled too:

1. Sign up for a **free** OMDb API key at **https://www.omdbapi.com/apikey.aspx** (choose the free 1,000-requests/day tier). You'll get an activation email — click the link in it to activate the key.
2. Open `config.json` in this folder (created automatically the first time you run the app) and paste your key in:
   ```json
   { "omdb_api_key": "your-key-here" }
   ```
3. Restart the app. Barcode lookups will now also fill in year, genre, and director (and a plot summary in Notes, if Notes is empty).

If a title can't be matched on OMDb (common for obscure titles, box sets, or foreign releases), you'll just get title/format as before and can fill the rest in by hand.

## Using it

1. Either click **Start camera scan** and point the camera at the barcode on a disc case, or type/paste the barcode number into the Barcode field and click **Look up**.
2. The title and format get pre-filled if a match is found — plus year, genre, and director if you've set up an OMDb key (see above).
3. Fill in / adjust the rest (shelf location, rating, watched status, notes) and click **Add to collection**.
4. If a barcode doesn't match anything (many disc UPCs aren't in the database), you'll just need to type the details in — the barcode is still saved with the entry.
5. Use the search box and filters to find things later, and **Edit**/**Delete** from the table.

## Data

Everything is stored locally in `collection.db` (SQLite) in this folder. To back up your collection, just copy that file. To reset, delete it and restart the app — it will recreate an empty database.

## Notes / possible upgrades

- Want even richer metadata (poster art, cast)? OMDb also returns a `Poster` URL and `Actors` field in its response — `omdb_lookup()` in `app.py` already fetches the full OMDb payload, so those are easy to wire into the form if you want them.
- Want multi-device access without a phone-HTTPS workaround? Deploy this to a small always-on machine (e.g. a Raspberry Pi or a cheap VPS) with a real HTTPS certificate.
