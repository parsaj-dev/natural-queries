"""The text each table is embedded as.

One document per table: its name, its description, and every column with its
description. Foreign keys are left out on purpose: the retrievers follow them
after the search, so a join partner never has to win on similarity alone.
"""

import hashlib

from app.schema import Schema, get_schema
from app.schema.models import Table


def table_document(table: Table) -> str:
    lines = [f"Table {table.name.replace('_', ' ')}"]
    if table.description:
        lines.append(table.description)
    for col in table.columns:
        line = col.name.replace("_", " ")
        if col.description:
            line += f": {col.description}"
        lines.append(line)
    return "\n".join(lines)


def table_documents(schema: Schema | None = None) -> dict[str, str]:
    schema = schema or get_schema()
    return {table.name: table_document(table) for table in schema.tables}


def document_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def fk_neighbors(schema: Schema, tables: set[str]) -> set[str]:
    """Tables one foreign-key hop from the given set, in either direction."""
    neighbors: set[str] = set()
    for table in schema.tables:
        for fk in table.foreign_keys:
            if table.name in tables:
                neighbors.add(fk.references_table)
            if fk.references_table in tables:
                neighbors.add(table.name)
    return neighbors
