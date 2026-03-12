# Pakistan Ecommerce Price Intelligence

Production-ready stack for Pakistan-focused ecommerce price intelligence:
async discovery + crawler, deterministic product matching, PostgreSQL storage,
Flask API, and Next.js frontend.

## Overview

The platform discovers Pakistani ecommerce sites, crawls product pages at scale,
extracts prices in PKR, and serves structured product intelligence through a
Flask API consumed by a Next.js UI.

## Architecture

```
Discovery -> Crawler -> Universal Parser -> Pipeline -> PostgreSQL
                                                |
                                                v
                                     Services -> Flask API -> Next.js UI
```

## Key Features

- Async crawler with proxy rotation, retries, rate limiting, and JS rendering.
- Deterministic product matching: stable `product_id` across stores.
- PostgreSQL-backed storage and price history.
- Fast search via PostgreSQL full-text search.
- Deal detection based on 30-day average price.
- Background crawling that does not block API requests.
- Routing and distance utilities (OSRM / MapTiler).

## Project Structure (Core)

```
price_intelligence/
├── app.py
├── run_crawler.py
├── config.py
├── crawler/
├── discovery/
├── network/
├── pipeline/
├── rendering/
├── scrapers/
├── services/
├── maps/
├── utils/
├── frontend/
├── requirements.txt
├── requirements.scraper.txt
├── Dockerfile
├── docker-compose.yml
└── README.md
```

## Environment Variables

Set these in the root `.env`:

```
STORAGE_BACKEND=postgres
POSTGRES_DSN=postgresql://user:password@localhost:5432/price_intelligence

# Optional
MAPTILER_API_KEY=
MAPTILER_BASE_URL=https://api.maptiler.com
MAPTILER_PROFILE=driving
OSRM_BASE_URL=https://router.project-osrm.org
```

## Local Installation

1. Create a virtual environment and install dependencies:
```
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
pip install -r requirements.scraper.txt
```

2. Ensure PostgreSQL is running and create the database:
```
createdb price_intelligence
```

## Running Locally

1. Start the Flask API:
```
python app.py
```

2. Start the async crawler:
```
python run_crawler.py
```

3. Start the Next.js frontend:
```
cd frontend
npm install
npm run dev
```

API default: `http://localhost:5000`  
Frontend default: `http://localhost:3000`

## API Endpoints (Core)

- `GET /api/search?q=` -> fast full-text search
- `GET /api/deals` -> top discounted products
- `GET /api/products/{product_id}/history` -> last 30 days of price points
- `POST /api/crawl/start` -> trigger background crawl
- `GET /api/products/electronics` -> product catalog
- `POST /api/optimize` -> best store for user location
- `POST /api/route` -> route + distance

## Deployment (Docker)

```
docker compose up --build
```

Services:
- `flask_api` at `http://localhost:5000`
- `postgres` at `localhost:5432`
- `crawler_worker` runs `run_crawler.py`

If you use Playwright rendering, install browsers:
```
python -m playwright install
```

## Notes

- The crawler writes `product_id`, `product_name`, `brand`, `model`,
  `store_name`, `store_domain`, `price`, `currency`, `product_url`, and
  `crawled_at`.
- Deal detection uses the 30-day average price from `price_history`.
- Search is optimized using PostgreSQL full-text search indexes.
