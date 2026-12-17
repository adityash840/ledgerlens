"""Generate the sample ERP warehouse: deterministic (seeded), realistic enough to ask real questions of.

Two years (2024-2025) of an Indian electronics distributor: ~1.5k customers, ~120 products, ~20k sales orders
with festive-season peaks (Oct/Nov) and fiscal-year-end pushes (Mar), invoices with late payers, stock levels
and supplier deliveries that are sometimes late.

    python -m app.db.seed                    # writes data/erp.db
    python -m app.db.seed --url postgresql+psycopg://user:pass@host/db
"""

from __future__ import annotations

import argparse
import math
import os
import random
import re
from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, Table, create_engine, insert, text

from app.config import get_settings
from app.db import schema as s

AS_OF = date(2025, 12, 31)
START = date(2024, 1, 1)

REGIONS = {
    1: ("North", ["Delhi", "Gurugram", "Noida", "Jaipur", "Lucknow", "Chandigarh"]),
    2: ("South", ["Bengaluru", "Chennai", "Hyderabad", "Kochi", "Coimbatore"]),
    3: ("East", ["Kolkata", "Bhubaneswar", "Patna", "Guwahati"]),
    4: ("West", ["Mumbai", "Pune", "Ahmedabad", "Surat", "Nagpur"]),
}
WAREHOUSES = [
    (1, "Delhi NCR Hub", "Gurugram", 1),
    (2, "Bengaluru DC", "Bengaluru", 2),
    (3, "Chennai DC", "Chennai", 2),
    (4, "Kolkata DC", "Kolkata", 3),
    (5, "Mumbai Hub", "Mumbai", 4),
    (6, "Pune DC", "Pune", 4),
]
CATEGORIES = {
    1: ("Laptops", (38_000, 140_000), ["Notebook", "Ultrabook", "Workstation", "Chromebook"]),
    2: ("Smartphones", (9_000, 95_000), ["Phone", "Phone Pro", "Phone Lite"]),
    3: ("Tablets", (12_000, 70_000), ["Tab", "Tab Pro"]),
    4: ("Monitors", (7_000, 45_000), ['24" Monitor', '27" Monitor', '32" 4K Monitor']),
    5: ("Networking", (1_500, 28_000), ["Wi-Fi Router", "Mesh Kit", "Managed Switch", "Access Point"]),
    6: ("Storage", (2_500, 30_000), ["SSD 1TB", "SSD 2TB", "NAS", "Portable HDD"]),
    7: ("Audio", (900, 25_000), ["Earbuds", "Headphones", "Soundbar", "Speaker"]),
    8: ("Printers", (6_000, 48_000), ["Laser Printer", "Ink Tank Printer", "Label Printer"]),
    9: ("Accessories", (300, 6_000), ["Keyboard", "Mouse", "USB-C Hub", "Charger", "Laptop Bag", "Webcam"]),
    10: ("Smart Home", (1_200, 15_000), ["Smart Plug", "Security Camera", "Smart Bulb Pack", "Video Doorbell"]),
}
BRANDS = ["Aarav", "Nimbus", "Vertex", "Kestrel", "Orion", "Tejas", "Zenith", "Indus"]
SUPPLIER_COUNTRIES = ["India", "India", "India", "China", "China", "Taiwan", "Vietnam", "South Korea", "USA"]
NAME_A = [
    "Sharma",
    "Patel",
    "Reddy",
    "Iyer",
    "Gupta",
    "Mehta",
    "Nair",
    "Das",
    "Singh",
    "Kulkarni",
    "Bose",
    "Agarwal",
    "Joshi",
    "Menon",
    "Chatterjee",
    "Rao",
    "Kapoor",
    "Desai",
    "Pillai",
    "Banerjee",
]
NAME_B = [
    "Electronics",
    "Traders",
    "Infotech",
    "Systems",
    "Retail",
    "Digital",
    "Technologies",
    "Enterprises",
    "Solutions",
    "Computers",
    "Mart",
    "Distributors",
]
FIRST = [
    "Aarav",
    "Vivaan",
    "Aditya",
    "Ishaan",
    "Rohan",
    "Ananya",
    "Diya",
    "Priya",
    "Kavya",
    "Sneha",
    "Arjun",
    "Rahul",
    "Neha",
    "Pooja",
    "Karan",
    "Meera",
    "Siddharth",
    "Nikhil",
    "Riya",
    "Tanvi",
]
# Demand by month: Diwali (Oct/Nov), fiscal-year-end (Mar), a soft monsoon (Jul/Aug).
SEASON = {1: 0.9, 2: 0.95, 3: 1.25, 4: 0.9, 5: 0.9, 6: 0.85, 7: 0.8, 8: 0.85, 9: 1.05, 10: 1.6, 11: 1.5, 12: 1.15}


def _chunks(rows: list[dict[str, Any]], n: int = 5000) -> Iterable[list[dict[str, Any]]]:
    for i in range(0, len(rows), n):
        yield rows[i : i + n]


def generate(seed: int = 42) -> dict[Table, list[dict[str, Any]]]:
    rng = random.Random(seed)
    out: dict[Table, list[dict[str, Any]]] = {}

    out[s.regions] = [{"region_id": rid, "name": name} for rid, (name, _) in REGIONS.items()]
    out[s.warehouses] = [{"warehouse_id": w, "name": n, "city": c, "region_id": r} for w, n, c, r in WAREHOUSES]
    out[s.product_categories] = [{"category_id": cid, "name": v[0]} for cid, v in CATEGORIES.items()]

    # ---- products ----
    products: list[dict[str, Any]] = []
    pid = 0
    for cid, (_, (lo, hi), kinds) in CATEGORIES.items():
        for kind in kinds:
            for brand in rng.sample(BRANDS, k=3):
                pid += 1
                price = round(math.exp(rng.uniform(math.log(lo), math.log(hi))) / 10) * 10 - 1
                margin = rng.uniform(0.12, 0.35) if cid != 9 else rng.uniform(0.35, 0.55)
                products.append(
                    {
                        "product_id": pid,
                        "sku": f"{CATEGORIES[cid][0][:3].upper()}-{pid:04d}",
                        "name": f"{brand} {kind}",
                        "category_id": cid,
                        "unit_cost": round(price * (1 - margin), 2),
                        "list_price": float(price),
                        "is_active": rng.random() > 0.08,
                    }
                )
    out[s.products] = products
    active = [p for p in products if p["is_active"]]
    popularity = [rng.paretovariate(1.6) for _ in active]

    # ---- customers ----
    customers: list[dict[str, Any]] = []
    for cid in range(1, 1501):
        region = rng.choices(list(REGIONS), weights=[30, 28, 14, 28])[0]
        seg = rng.choices(["Enterprise", "SMB", "Retail"], weights=[12, 38, 50])[0]
        name = f"{rng.choice(NAME_A)} {rng.choice(NAME_B)}" + (" Pvt Ltd" if seg != "Retail" else "")
        customers.append(
            {
                "customer_id": cid,
                "name": f"{name} #{cid}" if rng.random() < 0.3 else name,
                "segment": seg,
                "region_id": region,
                "city": rng.choice(REGIONS[region][1]),
                "email": f"accounts{cid}@{name.split()[0].lower()}{cid}.example.in",
                "phone": f"+91-9{rng.randint(100000000, 999999999)}",
                "created_at": START - timedelta(days=rng.randint(0, 900)) + timedelta(days=rng.randint(0, 600)),
            }
        )
    out[s.customers] = customers
    cust_weight = [rng.paretovariate(1.3) * {"Enterprise": 4, "SMB": 2, "Retail": 1}[c["segment"]] for c in customers]

    # ---- employees ----
    employees: list[dict[str, Any]] = []
    eid = 0
    reps_by_region: dict[int, list[int]] = {r: [] for r in REGIONS}
    for region in REGIONS:
        for role, n in (("Sales Manager", 2), ("Sales Rep", 8)):
            for _ in range(n):
                eid += 1
                employees.append(
                    {
                        "employee_id": eid,
                        "name": f"{rng.choice(FIRST)} {rng.choice(NAME_A)}",
                        "role": role,
                        "region_id": region,
                        "hire_date": date(2019, 1, 1) + timedelta(days=rng.randint(0, 2300)),
                        "salary": float(rng.randint(9, 16) * 100_000 if role == "Sales Rep" else rng.randint(20, 32) * 100_000),
                    }
                )
                if role == "Sales Rep":
                    reps_by_region[region].append(eid)
    out[s.employees] = employees
    rep_skill = {e: rng.uniform(0.6, 1.6) for r in reps_by_region.values() for e in r}

    # ---- sales orders, items, invoices, payments ----
    orders: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    invoices: list[dict[str, Any]] = []
    payments: list[dict[str, Any]] = []
    late_payers = {c["customer_id"] for c in customers if rng.random() < 0.07}
    oid = inv_id = pay_id = 0
    day = START
    while day <= AS_OF:
        growth = 1.0 + 0.18 * ((day - START).days / 365)
        weekday = 0.55 if day.weekday() == 6 else 1.0
        n_orders = _poisson(rng, 24 * SEASON[day.month] * growth * weekday)
        for _ in range(n_orders):
            oid += 1
            cust = rng.choices(customers, weights=cust_weight)[0]
            region = cust["region_id"]
            rep = rng.choices(reps_by_region[region], weights=[rep_skill[e] for e in reps_by_region[region]])[0]
            recent = (AS_OF - day).days < 8
            status = "shipped" if recent else rng.choices(["completed", "cancelled", "returned"], [90, 6, 4])[0]
            channel = rng.choices(["online", "direct", "partner"], [45, 35, 20])[0]
            orders.append(
                {
                    "order_id": oid,
                    "customer_id": cust["customer_id"],
                    "employee_id": rep,
                    "order_date": day,
                    "status": status,
                    "channel": channel,
                }
            )
            seg = cust["segment"]
            total = 0.0
            for line in range(1, rng.choices([1, 2, 3, 4, 5], [40, 28, 17, 10, 5])[0] + 1):
                prod = rng.choices(active, weights=popularity)[0]
                qty = {"Enterprise": rng.randint(5, 40), "SMB": rng.randint(1, 12), "Retail": rng.randint(1, 3)}[seg]
                price = round(prod["list_price"] * (1.03 if day.year == 2025 else 1.0) * rng.uniform(0.97, 1.02), 2)
                disc = (
                    round({"Enterprise": rng.uniform(5, 15), "SMB": rng.uniform(0, 8), "Retail": rng.uniform(0, 3)}[seg] * 2) / 2
                )
                items.append(
                    {
                        "order_id": oid,
                        "line_no": line,
                        "product_id": prod["product_id"],
                        "quantity": qty,
                        "unit_price": price,
                        "discount_pct": disc,
                    }
                )
                total += qty * price * (1 - disc / 100)
            if status == "cancelled":
                continue
            inv_id += 1
            inv_date = day + timedelta(days=rng.randint(0, 2))
            terms = 45 if seg == "Enterprise" else 30 if seg == "SMB" else 0
            due = inv_date + timedelta(days=terms)
            amount = round(total, 2)
            if status == "returned":
                invoices.append(
                    {
                        "invoice_id": inv_id,
                        "order_id": oid,
                        "invoice_date": inv_date,
                        "due_date": due,
                        "amount": amount,
                        "status": "credited",
                    }
                )
                continue
            age = (AS_OF - inv_date).days
            late = cust["customer_id"] in late_payers
            p_unpaid = 0.55 if age < 30 else 0.25 if age < 60 else (0.35 if late else 0.015)
            if rng.random() < p_unpaid:
                inv_status = "overdue" if due < AS_OF else "open"
            else:
                inv_status = "paid"
                delay = rng.randint(15, 75) if late else rng.randint(-10, 12)
                pay_date = min(AS_OF, max(inv_date, due + timedelta(days=delay)))
                parts = 2 if amount > 400_000 and rng.random() < 0.5 else 1
                for k in range(parts):
                    pay_id += 1
                    payments.append(
                        {
                            "payment_id": pay_id,
                            "invoice_id": inv_id,
                            "payment_date": min(AS_OF, pay_date + timedelta(days=k * rng.randint(5, 20))),
                            "amount": round(amount / parts, 2),
                            "method": "UPI"
                            if seg == "Retail" and amount < 100_000
                            else rng.choice(["NEFT", "RTGS", "Cheque", "Card"]),
                        }
                    )
            invoices.append(
                {
                    "invoice_id": inv_id,
                    "order_id": oid,
                    "invoice_date": inv_date,
                    "due_date": due,
                    "amount": amount,
                    "status": inv_status,
                }
            )
        day += timedelta(days=1)
    out[s.sales_orders], out[s.sales_order_items], out[s.invoices], out[s.payments] = orders, items, invoices, payments

    # ---- suppliers, purchase orders ----
    suppliers: list[dict[str, Any]] = [
        {
            "supplier_id": i,
            "name": f"{rng.choice(BRANDS)} {rng.choice(['Components', 'Imports', 'Manufacturing', 'Supply Co', 'Industries'])}",
            "country": rng.choice(SUPPLIER_COUNTRIES),
            "rating": round(rng.uniform(2.8, 5.0), 1),
        }
        for i in range(1, 26)
    ]
    out[s.suppliers] = suppliers
    pos: list[dict[str, Any]] = []
    po_items: list[dict[str, Any]] = []
    for po in range(1, 1601):
        sup = rng.choice(suppliers)
        od = START + timedelta(days=rng.randint(0, (AS_OF - START).days))
        lead = rng.randint(7, 21) if sup["country"] == "India" else rng.randint(21, 45)
        exp = od + timedelta(days=lead)
        slip = round(rng.gauss((5.0 - float(sup["rating"])) * 4, 3))
        rec: date | None = exp + timedelta(days=slip)
        status = "received"
        if rec is not None and rec > AS_OF:
            rec, status = None, "open"
        if rng.random() < 0.03:
            rec, status = None, "cancelled"
        pos.append(
            {
                "po_id": po,
                "supplier_id": sup["supplier_id"],
                "warehouse_id": rng.randint(1, 6),
                "order_date": od,
                "expected_date": exp,
                "received_date": rec,
                "status": status,
            }
        )
        for line in range(1, rng.randint(1, 4) + 1):
            prod = rng.choice(active)
            po_items.append(
                {
                    "po_id": po,
                    "line_no": line,
                    "product_id": prod["product_id"],
                    "quantity": rng.randint(20, 300),
                    "unit_cost": round(prod["unit_cost"] * rng.uniform(0.95, 1.05), 2),
                }
            )
    out[s.purchase_orders], out[s.purchase_order_items] = pos, po_items

    # ---- inventory ----
    out[s.inventory] = [
        {
            "warehouse_id": w[0],
            "product_id": p["product_id"],
            "qty_on_hand": rng.randint(0, 25) if rng.random() < 0.1 else rng.randint(30, 400),
            "reorder_level": rng.randint(20, 80),
        }
        for w in WAREHOUSES
        for p in active
    ]
    return out


def _poisson(rng: random.Random, lam: float) -> int:
    # Knuth's method is fine for the small rates used here.
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def seed(
    url: str,
    *,
    force: bool = False,
    seed_value: int = 42,
    readonly_role: str | None = None,
    readonly_password: str | None = None,
) -> dict[str, int]:
    if url.startswith("sqlite:///"):
        path = Path(url.removeprefix("sqlite:///"))
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if not force:
                return {}
            path.unlink()
    engine = create_engine(url)
    if not url.startswith("sqlite"):
        s.metadata.drop_all(engine)
    s.metadata.create_all(engine)
    data = generate(seed_value)
    counts: dict[str, int] = {}
    with engine.begin() as conn:
        for table in s.metadata.sorted_tables:
            rows = data.get(table, [])
            for chunk in _chunks(rows):
                conn.execute(insert(table), chunk)
            counts[table.name] = len(rows)
    if engine.dialect.name == "postgresql" and readonly_role:
        grant_readonly(engine, readonly_role, readonly_password or "")
    engine.dispose()
    return counts


def grant_readonly(engine: Engine, role: str, password: str) -> None:
    """Postgres: a login role that can only SELECT, and cannot even see PII columns (column-level grants
    driven by the `pii: true` flags in the semantic layer). Third layer after the SQL guard and READ ONLY transactions."""
    from app.semantic.catalog import load_catalog

    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", role):
        raise ValueError(f"invalid role name {role!r}")
    pii = load_catalog().pii_columns
    with engine.begin() as conn:
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).first()
        verb = "ALTER" if exists else "CREATE"
        conn.execute(text(f"{verb} ROLE {role} LOGIN PASSWORD {_pg_literal(password)}"))
        conn.execute(text(f"ALTER ROLE {role} SET default_transaction_read_only = on"))
        conn.execute(text(f"ALTER ROLE {role} SET statement_timeout = '15s'"))
        conn.execute(text(f"GRANT CONNECT ON DATABASE {conn.engine.url.database} TO {role}"))
        conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
        conn.execute(text(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {role}"))
        for table in s.metadata.sorted_tables:
            hidden = pii.get(table.name, set())
            if hidden:
                cols = ", ".join(c.name for c in table.columns if c.name not in hidden)
                conn.execute(text(f"GRANT SELECT ({cols}) ON {table.name} TO {role}"))
            else:
                conn.execute(text(f"GRANT SELECT ON {table.name} TO {role}"))


def _pg_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def main() -> None:
    ap = argparse.ArgumentParser(description="Create the sample ERP warehouse.")
    ap.add_argument("--url", default=None, help="SQLAlchemy URL (default: WAREHOUSE_URL / data/erp.db)")
    ap.add_argument("--force", action="store_true", help="Replace an existing SQLite file")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--readonly-role", default=None, help="Postgres only: create/refresh this SELECT-only login role")
    args = ap.parse_args()
    url = args.url or get_settings().warehouse_url
    counts = seed(
        url,
        force=args.force,
        seed_value=args.seed,
        readonly_role=args.readonly_role,
        readonly_password=os.environ.get("READONLY_PASSWORD"),
    )
    if not counts:
        print(f"{url} already exists; use --force to rebuild.")
        return
    for name, n in counts.items():
        print(f"{name:>22}: {n:>7,}")


if __name__ == "__main__":
    main()
