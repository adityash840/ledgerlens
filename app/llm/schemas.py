"""Typed outputs the model must return (validated by Pydantic; invalid output is retried, never trusted)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SQLPlan(BaseModel):
    """A query that answers the question, or a clarifying question when the request is truly ambiguous."""

    reasoning: str = Field(
        description="Two or three short sentences: which tables, joins, filters and metric definition you use."
    )
    sql: str = Field(
        description="One read-only SELECT (or WITH ... SELECT) query in the requested dialect. Empty if clarification is needed."
    )
    assumptions: list[str] = Field(
        default_factory=list, description="Assumptions you made about an ambiguous request, e.g. 'last year = 2025'."
    )
    needs_clarification: bool = Field(
        default=False, description="True only if the answer would change materially depending on an unstated choice."
    )
    clarification_question: str | None = Field(
        default=None, description="One short question to ask the user when needs_clarification is true."
    )


class ChartSpec(BaseModel):
    type: Literal["bar", "line", "pie", "none"] = Field(
        description="bar for categories, line for time series, pie only for <=6 parts of a whole, none for single values or wide tables."
    )
    x: str | None = Field(default=None, description="Result column for the x axis / categories.")
    y: list[str] = Field(default_factory=list, description="Numeric result column(s) to plot.")
    title: str | None = None


class Answer(BaseModel):
    answer: str = Field(
        description="2-4 sentence answer for a business user with the key numbers. Markdown allowed. INR in lakh/crore where natural."
    )
    chart: ChartSpec
    follow_ups: list[str] = Field(default_factory=list, description="Two or three natural follow-up questions.")
