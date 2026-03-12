import os
import random
import re
import hashlib
import argparse
from datetime import datetime

from dotenv import load_dotenv
import psycopg2

load_dotenv('d:/Project/price_intelligence/.env')

DSN = os.environ.get('POSTGRES_DSN')
if not DSN:
    raise SystemExit('POSTGRES_DSN not set')

random.seed(42)

STORES = [
    ("daraz.pk", "Daraz.pk"),
    ("priceoye.pk", "PriceOye"),
    ("mega.pk", "Mega.pk"),
    ("telemart.pk", "Telemart.pk"),
    ("homeshopping.pk", "Homeshopping.pk"),
    ("shophive.com", "Shophive.com"),
]

MOBILE_BRANDS = ["Infinix", "Samsung", "Xiaomi", "Vivo", "Oppo", "Realme", "Tecno", "Apple", "Google"]
MOBILE_SERIES = {
    "Infinix": ["Hot", "Note", "Smart", "Zero", "GT"],
    "Samsung": ["Galaxy A", "Galaxy S", "Galaxy M"],
    "Xiaomi": ["Redmi Note", "Redmi", "Poco", "Xiaomi"],
    "Vivo": ["Y", "V", "X"],
    "Oppo": ["A", "Reno", "F"],
    "Realme": ["C", "Narzo", "GT"],
    "Tecno": ["Spark", "Camon", "Pova"],
    "Apple": ["iPhone"],
    "Google": ["Pixel"],
}
MOBILE_MODELS = {
    "Infinix": [10, 12, 20, 30, 40],
    "Samsung": [15, 25, 35, 55, 22, 23, 24],
    "Xiaomi": [11, 12, 13],
    "Vivo": [25, 27, 29, 36],
    "Oppo": [18, 28, 38, 58],
    "Realme": [9, 10, 11, 12],
    "Tecno": [10, 20, 30],
    "Apple": [12, 13, 14, 15],
    "Google": [7, 8, 9],
}
MOBILE_VARIANTS = {
    "default": ["", "Pro", "Plus", "Max", "Ultra", "Lite"],
    "Apple": ["", "Pro", "Pro Max", "Plus", "Mini"],
    "Google": ["", "Pro", "Pro XL"],
}

LAPTOP_BRANDS = ["Dell", "HP", "Lenovo", "Asus", "Acer", "Apple", "MSI"]
LAPTOP_SERIES = {
    "Dell": ["Inspiron", "Latitude", "XPS"],
    "HP": ["Victus", "Pavilion", "Envy"],
    "Lenovo": ["IdeaPad", "ThinkPad", "Legion"],
    "Asus": ["VivoBook", "ZenBook", "ROG"],
    "Acer": ["Aspire", "Nitro", "Swift"],
    "Apple": ["MacBook Air", "MacBook Pro"],
    "MSI": ["Katana", "GF", "Stealth"],
}

CATEGORIES = {
    'tv': {
        'brands': ['Samsung', 'LG', 'Sony', 'TCL', 'Hisense'],
        'sizes': [32, 43, 50, 55, 65, 75],
        'series': ['UHD', 'QLED', 'OLED', 'LED', 'Smart'],
        'base': 35000,
        'step': 9000,
    },
    'ac': {
        'brands': ['Dawlance', 'Gree', 'Haier', 'Kenwood', 'Orient'],
        'tons': [1.0, 1.5, 2.0],
        'series': ['Inverter', 'Turbo', 'ECO', 'Heat & Cool'],
        'base': 95000,
        'step': 15000,
    },
    'laptop': {
        'base': 120000,
        'step': 22000,
    },
    'mobile': {
        'base': 28000,
        'step': 18000,
    },
    'paints': {
        'brands': ['Dulux', 'Nippon', 'Berger', 'Brighto', 'Diamond'],
        'series': ['Weathershield', 'Matex', 'Luxol', 'Plastic Emulsion', 'Weather Guard'],
        'sizes': ['1L', '4L', '10L', '20L'],
        'base': 1200,
        'step': 850,
    },
    'cars': {
        'brands': ['Suzuki', 'Honda', 'Toyota', 'Kia', 'Hyundai', 'Changan'],
        'series': ['Alto', 'City', 'Corolla', 'Sportage', 'Tucson', 'Alsvin'],
        'variants': ['Base', 'Mid', 'Top', 'Automatic', 'Manual'],
        'base': 2200000,
        'step': 350000,
    },
    'bikes': {
        'brands': ['Honda', 'Yamaha', 'Suzuki', 'Bajaj', 'United', 'Road Prince'],
        'series': ['CD 70', 'CG 125', 'YBR 125', 'GS 150', 'US 70', 'Wego 150'],
        'variants': ['Standard', 'Special Edition', 'Euro 2', 'Euro 3'],
        'base': 120000,
        'step': 22000,
    },
    'electronics': {
        'brands': ['Haier', 'Dawlance', 'Orient', 'Samsung', 'Philips', 'Anker', 'Xiaomi'],
        'series': ['Refrigerator', 'Washing Machine', 'Microwave Oven', 'Soundbar', 'Air Fryer', 'Power Bank', 'Smart Band'],
        'variants': ['Standard', 'Inverter', 'Pro', 'Plus', 'Mini'],
        'base': 18000,
        'step': 25000,
    },
}


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or hashlib.sha1(text.encode('utf-8')).hexdigest()[:12]


def make_product_name(category: str, cfg: dict) -> str:
    if category == 'tv':
        brand = random.choice(cfg['brands'])
        size = random.choice(cfg['sizes'])
        series = random.choice(cfg['series'])
        return f"{brand} {size}\" {series} Smart TV"
    if category == 'ac':
        brand = random.choice(cfg['brands'])
        ton = random.choice(cfg['tons'])
        series = random.choice(cfg['series'])
        ton_label = f"{ton:g} Ton"
        return f"{brand} {ton_label} {series} AC"
    if category == 'laptop':
        brand = random.choice(LAPTOP_BRANDS)
        series = random.choice(LAPTOP_SERIES[brand])
        if brand == "Apple":
            chip = random.choice(["M2", "M3", "M4"])
            size = random.choice([13, 14, 15, 16])
            return f"Apple {series} {size}\" {chip}"
        cpu = random.choice(["i3", "i5", "i7", "Ryzen 5", "Ryzen 7"])
        ram = random.choice([8, 16, 32])
        storage = random.choice([256, 512, 1024])
        return f"{brand} {series} {cpu} {ram}GB {storage}GB Laptop"
    if category == 'mobile':
        brand = random.choice(MOBILE_BRANDS)
        series = random.choice(MOBILE_SERIES[brand])
        model = random.choice(MOBILE_MODELS[brand])
        variant_list = MOBILE_VARIANTS.get(brand, MOBILE_VARIANTS['default'])
        variant = random.choice(variant_list)
        storage = random.choice([64, 128, 256, 512])
        if brand == "Apple":
            name = f"Apple {series} {model} {variant}".strip()
        elif brand == "Google":
            name = f"Google {series} {model} {variant}".strip()
        else:
            name = f"{brand} {series} {model} {variant}".strip()
        name = re.sub(r"\s+", " ", name)
        return f"{name} {storage}GB"
    if category == 'paints':
        brand = random.choice(cfg['brands'])
        series = random.choice(cfg['series'])
        size = random.choice(cfg['sizes'])
        return f"{brand} {series} {size} Paint"
    if category == 'cars':
        brand = random.choice(cfg['brands'])
        series = random.choice(cfg['series'])
        variant = random.choice(cfg['variants'])
        year = random.choice([2024, 2025])
        return f"{brand} {series} {variant} {year}"
    if category == 'bikes':
        brand = random.choice(cfg['brands'])
        series = random.choice(cfg['series'])
        variant = random.choice(cfg['variants'])
        return f"{brand} {series} {variant}"
    brand = random.choice(cfg['brands'])
    series = random.choice(cfg['series'])
    variant = random.choice(cfg['variants'])
    return f"{brand} {series} {variant}"


def price_for(category: str, cfg: dict) -> int:
    base = cfg['base']
    step = cfg['step']
    return int(base + random.randint(0, 5) * step + random.randint(0, step))


def seed_products(total_per_category: int = 500) -> int:
    inserted = 0
    conn = psycopg2.connect(DSN)
    try:
        with conn.cursor() as cur:
            for category, cfg in CATEGORIES.items():
                for i in range(total_per_category):
                    name = make_product_name(category, cfg)
                    price = price_for(category, cfg)
                    domain, store_name = random.choice(STORES)
                    slug = slugify(f"{name}-{store_name}-{i}")
                    product_url = f"https://seed.{domain}/{category}/{slug}"
                    product_id = hashlib.sha1(f"{name}-{domain}".encode('utf-8')).hexdigest()[:20]
                    store_id = hashlib.sha1(domain.encode('utf-8')).hexdigest()[:12]
                    cur.execute(
                        """
                        INSERT INTO products (
                            domain, product_id, product_name, brand, model,
                            store_id, store_name, store_domain, product, store,
                            price, currency, product_url, url, category,
                            image, image_url, city, address, phone, crawled_at, scraped_at
                        ) VALUES (
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, NOW(), NOW()
                        )
                        ON CONFLICT (product_url) DO NOTHING
                        """,
                        (
                            domain,
                            product_id,
                            name,
                            name.split()[0],
                            " ".join(name.split()[1:3]) if len(name.split()) > 2 else name,
                            store_id,
                            store_name,
                            domain,
                            name,
                            store_name,
                            price,
                            "PKR",
                            product_url,
                            product_url,
                            category,
                            "",
                            "",
                            "",
                            "",
                            "",
                        ),
                    )
                    inserted += cur.rowcount
        conn.commit()
    finally:
        conn.close()
    return inserted


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-category", type=int, default=500)
    args = parser.parse_args()
    count = seed_products(total_per_category=max(1, args.per_category))
    print(f"Inserted {count} seed products at {datetime.now().isoformat(timespec='seconds')}")
