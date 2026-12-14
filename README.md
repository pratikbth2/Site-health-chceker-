# Website Health Checker

A small web app that checks a website and gives it a 0–100 health score.
FastAPI backend and a plain HTML/CSS/JS frontend. No database and no build step.

It reports:

- **Status:** up or down, plus the HTTP status code
- **Response time** in ms
- **Redirects:** whether the URL redirected, and the final URL
- **Page size** in KB or MB
- **SSL:** whether the final URL is HTTPS, certificate validity, expiry date and days left
- **Basic SEO:** `<title>`, `<meta name="description">` and `<meta name="viewport">`
- **Broken links** (optional checkbox): checks up to 10 links on the page and lists any that return 404
- **Recent checks:** the last 10 checks are saved in a database and listed under the form
- **Google PageSpeed score** (optional checkbox): the Lighthouse mobile performance score and Core Web Vitals. Needs a free API key (see below)

## Run locally

You need Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload
```

Open http://localhost:8000 for the app, or http://localhost:8000/docs for the interactive API docs.

### API

`POST /api/check`

```json
{ "url": "google.com", "check_links": false, "pagespeed": false }
```

- A missing `https://` is added automatically. Spaces and quotes around the URL are trimmed.
- Invalid input such as `hello` returns **422** with a readable `detail` message.
- A site that doesn't resolve, refuses the connection or times out (10 seconds) returns `"status": "down"` and `"error": "Site unreachable"`.

`GET /api/history?limit=10` returns the most recent checks, newest first.
`GET /health` returns `{"status": "ok"}`. `GET /api/config` lists which optional features are enabled.

### Settings (optional environment variables)

| Variable           | Default             | Purpose                          |
|--------------------|---------------------|----------------------------------|
| `CHECK_USER_AGENT` | Desktop Chrome UA   | User-Agent sent to checked sites |
| `PAGESPEED_API_KEY`| not set             | Turns on the PageSpeed option    |
| `DATABASE_URL`     | not set             | PostgreSQL URL for recent checks; SQLite is used when it's not set |
| `DB_PATH`          | `checks.db`         | SQLite file used when `DATABASE_URL` isn't set |

### Recent checks database (free)

Locally, history goes into a SQLite file, `checks.db`, with no setup. On Render's free tier the disk is wiped on every deploy and restart, so that history won't last. To keep it, create a free PostgreSQL database, for example on Neon, and set its connection string as `DATABASE_URL`. The table is created automatically, and only the newest 500 checks are kept. Render's own free Postgres works too, but it expires after 30 days.

If the database can't be reached, checks still work. History just stays empty, and the error is logged.

### Google PageSpeed key (free, optional)

Google rejects PageSpeed requests without a key almost every time, so the option stays greyed out until a key is set.

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project and enable the **PageSpeed Insights API**.
2. Under **APIs & Services → Credentials**, create an API key. It's free with a daily quota.
3. Set it before starting the app: `export PAGESPEED_API_KEY=your-key`. On Render, add it under the service's **Environment** settings.

## Run the tests

The tests need no internet access.

```bash
python -m unittest -v               # standard library only
```

Or use pytest, which runs the same tests:

```bash
pip install -r requirements-dev.txt
pytest
```

## How the 0–100 score is calculated

The score is the sum of five categories:

| Category      | Max | Points                                                                                 |
|---------------|----:|----------------------------------------------------------------------------------------|
| Availability  |  30 | 30 if the HTTP status is below 400, otherwise 0                                        |
| SSL           |  20 | 20 for a valid certificate on an HTTPS final URL; 10 if it expires in under 14 days; 0 if it's invalid or the site isn't HTTPS |
| Response time |  20 | Under 500 ms: 20. Under 1 s: 15. Under 2 s: 10. Under 4 s: 5. Slower: 0                 |
| SEO tags      |  15 | 5 each for a non-empty `<title>`, meta description and meta viewport                   |
| Page size     |  15 | Under 500 KB: 15. Under 1 MB: 12. Under 2 MB: 8. Under 5 MB: 4. Larger: 0               |
| **Total**     | **100** |                                                                                 |

Special cases:

- **Unreachable site:** the score is 0.
- **Error response (status 400 or above):** response time, SEO tags and page size score 0, because they would only describe the error page. SSL is still scored.
- **Non-HTML responses** such as JSON get 0 for SEO tags.
- **Broken links and the PageSpeed score don't affect the score.** They're shown separately.

Page size counts the bytes sent over the network, so a compressed page is measured at its compressed size.
Each response includes `score_explanation`, a one-line summary such as
`85/100 = uptime 30/30, SSL 20/20, speed 15/20, SEO tags 10/15, size 10/15.`, and `score_breakdown`, the points per category.
The rules are in `scoring.py`.

## Deploy on Render (free tier)

`render.yaml` defines one free web service that serves both the API and the frontend.

1. Push this project to a GitHub repository.
2. In the Render dashboard, choose **New → Blueprint** and select the repository.
3. Render reads `render.yaml` and deploys the service. You get a URL such as `https://website-health-checker.onrender.com`.

On the free tier, the service sleeps after 15 minutes without traffic. The first request after that takes about a minute while it wakes up.

## Project layout

```
main.py            FastAPI app: routes and request/response models
checker.py         URL cleaning and validation, fetching, SSL check, broken links
pagespeed.py       Optional Google PageSpeed Insights call
db.py              Recent-checks storage (SQLite or PostgreSQL)
html_checks.py     BeautifulSoup parsing: title, meta tags, link extraction
scoring.py         0–100 score
static/            index.html, style.css, app.js
tests/             unittest tests
render.yaml        Render Blueprint
```
