"""Load the semantic layer and turn it into retrievable documents and compact schema text for prompts."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml

HERE = Path(__file__).parent


@dataclass(frozen=True)
class Column:
    name: str
    description: str
    pii: bool = False


@dataclass(frozen=True)
class TableInfo:
    name: str
    description: str
    columns: tuple[Column, ...]
    joins: tuple[str, ...]

    def neighbours(self) -> set[str]:
        out: set[str] = set()
        for j in self.joins:
            out.update(t for t in re.findall(r"(\w+)\.\w+", j) if t != self.name)
        return out


@dataclass(frozen=True)
class Metric:
    name: str
    definition: str
    synonyms: tuple[str, ...]
    tables: tuple[str, ...]


@dataclass(frozen=True)
class Example:
    question: str
    sql: str


@dataclass(frozen=True)
class Doc:
    """One retrievable unit."""

    id: str
    kind: Literal["table", "metric", "example"]
    text: str
    tables: tuple[str, ...] = field(default=())


@dataclass(frozen=True)
class Catalog:
    tables: dict[str, TableInfo]
    metrics: dict[str, Metric]
    conventions: tuple[str, ...]
    examples: tuple[Example, ...]

    @property
    def pii_columns(self) -> dict[str, set[str]]:
        return {t.name: {c.name for c in t.columns if c.pii} for t in self.tables.values()}

    def docs(self) -> list[Doc]:
        docs: list[Doc] = []
        for t in self.tables.values():
            cols = "; ".join(f"{c.name}: {c.description}" for c in t.columns)
            docs.append(
                Doc(
                    f"table:{t.name}",
                    "table",
                    f"table {t.name} ({t.name.replace('_', ' ')}). {t.description} Columns: {cols}",
                    (t.name,),
                )
            )
        for m in self.metrics.values():
            docs.append(
                Doc(
                    f"metric:{m.name}",
                    "metric",
                    f"metric {m.name.replace('_', ' ')} (also called {', '.join(m.synonyms)}). {m.definition}",
                    m.tables,
                )
            )
        for i, ex in enumerate(self.examples):
            docs.append(Doc(f"example:{i}", "example", ex.question, tables_in_sql(ex.sql)))
        return docs

    def schema_text(self, tables: list[str]) -> str:
        """Compact, prompt-ready description of the given tables (columns, meaning, join keys)."""
        parts = []
        for name in tables:
            t = self.tables[name]
            cols = "\n".join(f"  - {c.name}: {c.description}{' [PII - do not select]' if c.pii else ''}" for c in t.columns)
            joins = f"\n  joins: {'; '.join(t.joins)}" if t.joins else ""
            parts.append(f"{t.name}: {t.description}\n{cols}{joins}")
        return "\n\n".join(parts)

    def expand(self, tables: list[str], limit: int) -> list[str]:
        """Add tables needed to join the retrieved ones (one hop), keeping retrieval order and a size limit."""
        out = list(dict.fromkeys(tables))
        for t in list(out):
            for n in sorted(self.tables[t].neighbours()):
                if len(out) >= limit:
                    return out
                if n not in out and any(n in self.tables[o].neighbours() or o in self.tables[n].neighbours() for o in out):
                    out.append(n)
        return out


def tables_in_sql(sql: str) -> tuple[str, ...]:
    import sqlglot
    from sqlglot import exp

    try:
        tree = sqlglot.parse_one(sql, read="sqlite")
    except sqlglot.errors.ParseError:
        return ()
    ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    return tuple(sorted({t.name for t in tree.find_all(exp.Table) if t.name not in ctes}))


def _column(name: str, v: Any) -> Column:
    if isinstance(v, dict):
        return Column(name, str(v.get("description", "")), bool(v.get("pii", False)))
    return Column(name, str(v))


@lru_cache
def load_catalog(catalog_path: Path = HERE / "catalog.yaml", examples_path: Path = HERE / "examples.yaml") -> Catalog:
    raw = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
    tables = {
        name: TableInfo(name, t["description"], tuple(_column(c, v) for c, v in t["columns"].items()), tuple(t.get("joins", [])))
        for name, t in raw["tables"].items()
    }
    metrics = {
        name: Metric(name, m["definition"], tuple(m.get("synonyms", [])), tuple(m.get("tables", [])))
        for name, m in raw.get("metrics", {}).items()
    }
    examples = tuple(Example(e["question"], e["sql"].strip()) for e in yaml.safe_load(examples_path.read_text(encoding="utf-8")))
    return Catalog(tables, metrics, tuple(raw.get("conventions", [])), examples)
