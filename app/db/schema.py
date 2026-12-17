"""The sample ERP warehouse: sales, finance, inventory and procurement for an Indian electronics distributor."""

from sqlalchemy import Boolean, Column, Date, ForeignKey, Integer, MetaData, Numeric, String, Table

# Money is NUMERIC (exact), as in a real ERP. asdecimal=False hands Python floats to the app.
Money = Numeric(14, 2, asdecimal=False)

metadata = MetaData()

regions = Table(
    "regions",
    metadata,
    Column("region_id", Integer, primary_key=True),
    Column("name", String(32), nullable=False),
)

customers = Table(
    "customers",
    metadata,
    Column("customer_id", Integer, primary_key=True),
    Column("name", String(120), nullable=False),
    Column("segment", String(16), nullable=False),
    Column("region_id", Integer, ForeignKey("regions.region_id"), nullable=False),
    Column("city", String(48), nullable=False),
    Column("email", String(120)),
    Column("phone", String(24)),
    Column("created_at", Date, nullable=False),
)

product_categories = Table(
    "product_categories",
    metadata,
    Column("category_id", Integer, primary_key=True),
    Column("name", String(48), nullable=False),
)

products = Table(
    "products",
    metadata,
    Column("product_id", Integer, primary_key=True),
    Column("sku", String(24), nullable=False, unique=True),
    Column("name", String(120), nullable=False),
    Column("category_id", Integer, ForeignKey("product_categories.category_id"), nullable=False),
    Column("unit_cost", Money, nullable=False),
    Column("list_price", Money, nullable=False),
    Column("is_active", Boolean, nullable=False),
)

suppliers = Table(
    "suppliers",
    metadata,
    Column("supplier_id", Integer, primary_key=True),
    Column("name", String(120), nullable=False),
    Column("country", String(48), nullable=False),
    Column("rating", Numeric(2, 1, asdecimal=False), nullable=False),
)

warehouses = Table(
    "warehouses",
    metadata,
    Column("warehouse_id", Integer, primary_key=True),
    Column("name", String(64), nullable=False),
    Column("city", String(48), nullable=False),
    Column("region_id", Integer, ForeignKey("regions.region_id"), nullable=False),
)

inventory = Table(
    "inventory",
    metadata,
    Column("warehouse_id", Integer, ForeignKey("warehouses.warehouse_id"), primary_key=True),
    Column("product_id", Integer, ForeignKey("products.product_id"), primary_key=True),
    Column("qty_on_hand", Integer, nullable=False),
    Column("reorder_level", Integer, nullable=False),
)

employees = Table(
    "employees",
    metadata,
    Column("employee_id", Integer, primary_key=True),
    Column("name", String(120), nullable=False),
    Column("role", String(32), nullable=False),
    Column("region_id", Integer, ForeignKey("regions.region_id"), nullable=False),
    Column("hire_date", Date, nullable=False),
    Column("salary", Money, nullable=False),
)

sales_orders = Table(
    "sales_orders",
    metadata,
    Column("order_id", Integer, primary_key=True),
    Column("customer_id", Integer, ForeignKey("customers.customer_id"), nullable=False),
    Column("employee_id", Integer, ForeignKey("employees.employee_id"), nullable=False),
    Column("order_date", Date, nullable=False),
    Column("status", String(16), nullable=False),
    Column("channel", String(16), nullable=False),
)

sales_order_items = Table(
    "sales_order_items",
    metadata,
    Column("order_id", Integer, ForeignKey("sales_orders.order_id"), primary_key=True),
    Column("line_no", Integer, primary_key=True),
    Column("product_id", Integer, ForeignKey("products.product_id"), nullable=False),
    Column("quantity", Integer, nullable=False),
    Column("unit_price", Money, nullable=False),
    Column("discount_pct", Numeric(5, 2, asdecimal=False), nullable=False),
)

invoices = Table(
    "invoices",
    metadata,
    Column("invoice_id", Integer, primary_key=True),
    Column("order_id", Integer, ForeignKey("sales_orders.order_id"), nullable=False),
    Column("invoice_date", Date, nullable=False),
    Column("due_date", Date, nullable=False),
    Column("amount", Money, nullable=False),
    Column("status", String(16), nullable=False),
)

payments = Table(
    "payments",
    metadata,
    Column("payment_id", Integer, primary_key=True),
    Column("invoice_id", Integer, ForeignKey("invoices.invoice_id"), nullable=False),
    Column("payment_date", Date, nullable=False),
    Column("amount", Money, nullable=False),
    Column("method", String(16), nullable=False),
)

purchase_orders = Table(
    "purchase_orders",
    metadata,
    Column("po_id", Integer, primary_key=True),
    Column("supplier_id", Integer, ForeignKey("suppliers.supplier_id"), nullable=False),
    Column("warehouse_id", Integer, ForeignKey("warehouses.warehouse_id"), nullable=False),
    Column("order_date", Date, nullable=False),
    Column("expected_date", Date, nullable=False),
    Column("received_date", Date),
    Column("status", String(16), nullable=False),
)

purchase_order_items = Table(
    "purchase_order_items",
    metadata,
    Column("po_id", Integer, ForeignKey("purchase_orders.po_id"), primary_key=True),
    Column("line_no", Integer, primary_key=True),
    Column("product_id", Integer, ForeignKey("products.product_id"), nullable=False),
    Column("quantity", Integer, nullable=False),
    Column("unit_cost", Money, nullable=False),
)
