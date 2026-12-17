"""Cross-dialect SQLAlchemy geometry column type for PostGIS + SQLite test compatibility.

On PostgreSQL, renders an authoritative ``geometry(<TYPE>, 4326)`` column and binds/extracts
via ``ST_GeomFromText(..., 4326)`` / ``ST_AsText(...)`` so spatial predicates like
``ST_Covers``, ``ST_Intersection``, and ``ST_DWithin`` operate on native PostGIS geometry.
On SQLite unit test databases, stores WKT text cleanly without faking PostGIS semantics.
"""

from __future__ import annotations

from typing import Any, Optional
from sqlalchemy import Text, func
from sqlalchemy.types import TypeDecorator, UserDefinedType


class _PostGISGeometry(UserDefinedType):
    cache_ok = True

    def __init__(self, geometry_type: str = "GEOMETRY", srid: int = 4326) -> None:
        self.geometry_type = geometry_type.upper()
        self.srid = srid

    def get_col_spec(self, **kw: Any) -> str:
        return f"geometry({self.geometry_type}, {self.srid})"

    def bind_expression(self, bindvalue: Any) -> Any:
        return func.ST_GeomFromText(bindvalue, self.srid)

    def column_expression(self, col: Any) -> Any:
        return func.ST_AsText(col)


class GeometryColumn(TypeDecorator):
    """Authoritative spatial geometry column backed by PostGIS on PostgreSQL."""

    impl = Text
    cache_ok = True

    def __init__(self, geometry_type: str = "GEOMETRY", srid: int = 4326) -> None:
        super().__init__()
        self.geometry_type = geometry_type.upper()
        self.srid = srid

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(
                _PostGISGeometry(geometry_type=self.geometry_type, srid=self.srid)
            )
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value: Optional[str], dialect: Any) -> Optional[str]:
        if value is None:
            return None
        return str(value)

    def process_result_value(self, value: Optional[str], dialect: Any) -> Optional[str]:
        return value
