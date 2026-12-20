"""Adapt database rows to the declared query projections."""
from typing import Any, TypeVar, cast

T = TypeVar("T")


def record(model: type[T], row: dict[str, Any] | None) -> T:
    """Check required TypedDict keys and normalize SQLite integer flags."""
    if row is None:
        raise LookupError(f"Expected a {model.__name__} row")
    missing = getattr(model, "__required_keys__") - row.keys()
    if missing:
        raise KeyError(f"{model.__name__} missing columns: {sorted(missing)}")
    for key, kind in model.__annotations__.items():
        if kind is bool:
            row[key] = bool(row[key])
    return cast(T, row)


def optional_record(model: type[T], row: dict[str, Any] | None) -> T | None:
    return None if row is None else record(model, row)


def records(model: type[T], rows: list[dict[str, Any]]) -> list[T]:
    return [record(model, row) for row in rows]
