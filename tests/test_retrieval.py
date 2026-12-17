import pytest

from app.retrieval.hybrid import get_retriever, tokenize
from app.semantic.catalog import load_catalog


def test_tokenize_stems_and_drops_stopwords():
    assert tokenize("What are the categories of products?") == ["category", "product"]


@pytest.mark.parametrize(
    "question,needed",
    [
        ("Total value of overdue invoices", {"invoices"}),
        ("Which suppliers deliver late?", {"purchase_orders", "suppliers"}),
        ("Revenue by product category", {"sales_order_items", "products", "product_categories"}),
        ("How many products are below reorder level per warehouse", {"inventory", "warehouses"}),
        ("Cash collected by payment method", {"payments"}),
    ],
)
def test_hybrid_finds_needed_tables(question, needed):
    got = set(get_retriever().retrieve(question).tables)
    assert needed <= got, f"missing {needed - got}"


def test_metric_glossary_is_retrieved_by_synonym():
    r = get_retriever().retrieve("What was our DSO for enterprise clients?")
    assert "days_sales_outstanding" in [m.name for m in r.metrics]


def test_join_expansion_adds_bridge_tables():
    c = load_catalog()
    out = c.expand(["product_categories", "sales_order_items"], limit=6)
    assert "products" in out


@pytest.mark.parametrize("mode", ["bm25", "vector", "hybrid"])
def test_all_modes_return_tables(mode):
    assert get_retriever().retrieve("revenue by region", mode=mode).tables
