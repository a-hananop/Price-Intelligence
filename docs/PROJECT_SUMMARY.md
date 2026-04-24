Project Summary: Pakistan Ecommerce Price Intelligence

Overview
This project discovers Pakistani ecommerce sites, crawls product pages at scale, extracts prices in PKR, and serves structured product intelligence through a Flask API consumed by a Next.js frontend.

What It Solves
- Automates price collection across multiple Pakistani stores
- Normalizes products and tracks price history
- Enables fast search, deal detection, and location-aware routing

Core Workflow
1. Discovery finds candidate ecommerce domains.
2. Crawler visits product pages and extracts structured data.
3. Pipeline normalizes products and writes to PostgreSQL.
4. Services expose APIs to the frontend for search, deals, and analytics.

Architecture
Discovery -> Crawler -> Universal Parser -> Pipeline -> PostgreSQL
                                                |
                                                v
                                     Services -> Flask API -> Next.js UI

Key Features
- Async crawler with proxy rotation, retries, rate limiting, and optional JS rendering
- Deterministic product matching with stable product IDs
- PostgreSQL-backed storage and price history
- Full-text search for fast queries
- Deal detection based on 30-day average price
- Background crawling that does not block API requests
- Routing and distance utilities (OSRM / MapTiler)

Project Structure (Core)
- app.py: Flask API entrypoint
- run_crawler.py: Crawler runner + daily scheduler
- config.py: Configuration defaults
- crawler/: async crawling engine
- discovery/: domain discovery and validation
- pipeline/: parsing + storage pipeline
- services/: API services
- frontend/: Next.js UI

How To Run (Local)
1. Create a virtual environment and install dependencies
   python -m venv .venv
   .\.venv\Scripts\activate
   pip install -r requirements.txt
   pip install -r requirements.scraper.txt
2. Ensure PostgreSQL is running and create the database
   createdb price_intelligence
3. Start the API
   python app.py
4. Start the crawler
   python run_crawler.py
5. Start the frontend
   cd frontend
   npm install
   npm run dev

Required Environment Variables (.env)
- STORAGE_BACKEND=postgres
- POSTGRES_DSN=postgresql://user:password@localhost:5432/price_intelligence

Optional Environment Variables
- CRAWLER_RENDER_JS=true|false
- CRAWLER_CONCURRENCY=500
- USE_CLOUDSCRAPER=true|false
- MAPTILER_API_KEY=
- MAPTILER_BASE_URL=https://api.maptiler.com
- MAPTILER_PROFILE=driving
- OSRM_BASE_URL=https://router.project-osrm.org

API Endpoints (Core)
- GET /api/search?q=
- GET /api/deals
- GET /api/products/{product_id}/history
- POST /api/crawl/start
- GET /api/products/electronics
- POST /api/optimize
- POST /api/route

Notes For Demo Video
- Show discovery running, then crawler output, then API search, then frontend UI.
- Mention that the crawler can run on a schedule via run_crawler.py.
- Highlight price history, deal detection, and full-text search.
