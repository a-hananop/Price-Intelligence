# Pakistan Ecommerce Discovery + Crawler

This is the new async crawling system built for Pakistan-focused ecommerce discovery and product extraction.

## Quick Start

Install dependencies:

```bash
pip install -r requirements.scraper.txt
```

1. Create a `.env` (or update your existing one) with optional discovery and storage settings:

```bash
# discovery
SEARXNG_BASE_URL=http://localhost:8080
# or SERPER_API_KEY=your_key
DISCOVERY_QUERIES=site:.pk "add to cart"|site:.pk "buy now"|site:.pk "online store"|site:.pk "Rs."
DISCOVERY_DIRECTORIES=https://www.daraz.pk/,https://www.priceoye.pk/

# crawler
CRAWLER_CONCURRENCY=500
CRAWLER_PER_DOMAIN_CONCURRENCY=2
CRAWLER_MAX_PRODUCTS=200
CRAWLER_RENDER_JS=false
USE_CLOUDSCRAPER=false

# storage
STORAGE_BACKEND=json
JSON_OUTPUT_DIR=data
```

2. Run discovery + crawling:

```bash
python run_crawler.py
```

3. To skip discovery and crawl known stores:

```bash
SEED_DOMAINS=daraz.pk,priceoye.pk,telemart.pk python run_crawler.py
```

## Output

- `data/domains.jsonl` - discovered and validated store domains
- `data/products.jsonl` - extracted product data

## Storage Backends

- JSONL (default): set `STORAGE_BACKEND=json`
- PostgreSQL: set `STORAGE_BACKEND=postgres` and `POSTGRES_DSN=...`
- MongoDB: set `STORAGE_BACKEND=mongo` and `MONGO_URI=...`
