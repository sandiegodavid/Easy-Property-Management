"""Field formatting, spreadsheet safety and privacy integration for DATA-004 CSV export."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import re
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.modules.exports.domain.models import (
    DisclosureOptions,
    ExportFieldDescriptor,
    FieldKind,
)
from app.modules.exports.domain.privacy import check_field_privacy, evaluate_field_disclosure

EXCEL_MAX_CELL_CHARS = 32_767
MAX_CSV_ROWS_INCLUDING_HEADER = 1_000_000
MAX_UNCOMPRESSED_PACKAGE_BYTES = 512 * 1024 * 1024

_FORMULA_TRIGGERS: frozenset[str] = frozenset({"=", "+", "-", "@", "\u2212"})
_LEADING_CONTROL_TRIGGERS: frozenset[str] = frozenset({"\t", "\r", "\n"})
_TEXT_LIKE_KINDS: frozenset[FieldKind] = frozenset(
    {
        FieldKind.ID,
        FieldKind.CODE,
        FieldKind.TEXT,
        FieldKind.TIMEZONE,
        FieldKind.PUBLIC_URL,
        FieldKind.MASKED_REFERENCE,
    }
)
_TWO_PLACES = Decimal("0.01")
_MAX_DECIMAL_ADJUSTED_EXPONENT = 18
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LOCAL_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$")


class ExportSerializationError(ValueError):
    """Non-PII serialization error raised on invalid values, privacy breaches or size caps."""

    def __init__(self, code: str, message: str, *, field_name: str | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.field_name = field_name


@dataclass(frozen=True)
class CellWarning:
    """Non-PII per-cell warning counted in export_summary.csv and README.txt."""

    code: str
    field_name: str


@dataclass(frozen=True)
class FormattedCell:
    """Formatted, spreadsheet-safe CSV cell value plus any non-PII warnings."""

    value: str
    warnings: tuple[CellWarning, ...] = ()


def format_usd_cents(cents: int) -> str:
    """Format exact integer USD cents as a 2-decimal string without currency symbols."""
    if isinstance(cents, bool) or not isinstance(cents, int):
        raise ExportSerializationError("invalid_money_value", "USD cents must be an integer.")
    amount = (Decimal(cents) / Decimal(100)).quantize(_TWO_PLACES)
    return format(amount, "f")


def format_basis_points_percent(basis_points: int) -> str:
    """Format recorded basis points as exact 2-decimal percentage (6000 -> '60.00')."""
    if isinstance(basis_points, bool) or not isinstance(basis_points, int):
        raise ExportSerializationError("invalid_percent_value", "Basis points must be an integer.")
    pct = (Decimal(basis_points) / Decimal(100)).quantize(_TWO_PLACES)
    return format(pct, "f")


def derive_last_included_on(ends_on_exclusive: date | str | None) -> str | None:
    """Derive inclusive last calendar day from an exclusive end date in the source calendar."""
    if ends_on_exclusive is None or ends_on_exclusive == "":
        return None
    exclusive_date = _parse_iso_date(ends_on_exclusive, field_name="ends_on_exclusive")
    return (exclusive_date - timedelta(days=1)).isoformat()


def format_local_datetime_from_utc(utc_value: datetime | str, time_zone: str) -> str:
    """Convert a UTC instant to local YYYY-MM-DDTHH:MM:SS in the recorded IANA zone."""
    tz = _load_zone(time_zone, field_name="time_zone")
    utc_dt = _parse_utc_datetime(utc_value, field_name="utc_timestamp")
    return utc_dt.astimezone(tz).strftime("%Y-%m-%dT%H:%M:%S")


def _load_zone(time_zone: str, *, field_name: str) -> ZoneInfo:
    if not isinstance(time_zone, str) or not time_zone.strip():
        raise ExportSerializationError(
            "invalid_timezone",
            "IANA time zone must be a non-empty string.",
            field_name=field_name,
        )
    try:
        return ZoneInfo(time_zone)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ExportSerializationError(
            "invalid_timezone",
            "Unknown or invalid IANA time zone.",
            field_name=field_name,
        ) from exc


def _is_forbidden_char(ch: str, *, allow_multiline: bool) -> bool:
    code = ord(ch)
    if 0xD800 <= code <= 0xDFFF:
        return True
    if code == 0x00 or code == 0x7F or 0x80 <= code <= 0x9F:
        return True
    if code < 0x20:
        return not (allow_multiline and ch in _LEADING_CONTROL_TRIGGERS)
    return False


def assert_safe_text_characters(value: str, *, allow_multiline: bool, field_name: str) -> None:
    """Reject binary values, surrogates and unsafe control characters without echoing input."""
    if not isinstance(value, str):
        raise ExportSerializationError(
            "invalid_binary_or_type",
            "Expected UTF-8 text value for CSV cell.",
            field_name=field_name,
        )
    for ch in value:
        if _is_forbidden_char(ch, allow_multiline=allow_multiline):
            raise ExportSerializationError(
                "invalid_control_data",
                "Cell contains unsupported control or non-UTF-8 characters.",
                field_name=field_name,
            )


def _is_ignorable_prefix_char(ch: str) -> bool:
    if ch.isspace():
        return True
    cat = unicodedata.category(ch)
    if cat in {"Cf", "Cc", "Zs", "Zl", "Zp"}:
        return True
    return ch in {"\u180e", "\u3164", "\uffa0", "\u115f", "\u1160"}


def _is_invisible_format_char(ch: str) -> bool:
    return unicodedata.category(ch) == "Cf"


def _first_significant_char(text: str) -> str | None:
    for ch in text:
        if _is_ignorable_prefix_char(ch):
            continue
        norm = unicodedata.normalize("NFKC", ch)
        for norm_ch in norm:
            if not _is_ignorable_prefix_char(norm_ch):
                return norm_ch
    return None


def neutralize_formula_cell(text: str) -> str:
    """Prefix risky text cells with an ASCII apostrophe without normalizing source text."""
    if not text:
        return text
    # Protect leading tab, CR or LF (even after invisible fillers or leading whitespace).
    for ch in text:
        if ch in _LEADING_CONTROL_TRIGGERS:
            return f"'{text}"
        if not _is_ignorable_prefix_char(ch):
            break
    # Check leading formula triggers after whitespace/control/invisible prefixes and NFKC.
    first_raw = _first_significant_char(text)
    if first_raw in _FORMULA_TRIGGERS:
        return f"'{text}"
    normalized = unicodedata.normalize("NFKC", text)
    first_norm = _first_significant_char(normalized)
    if first_norm in _FORMULA_TRIGGERS:
        return f"'{text}"
    return text


def _format_bool(raw: object, *, field_name: str) -> str:
    if not isinstance(raw, bool):
        raise ExportSerializationError(
            "invalid_bool_value",
            "Boolean CSV field requires a bool value.",
            field_name=field_name,
        )
    return "TRUE" if raw else "FALSE"


def _format_int(raw: object, *, field_name: str) -> str:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ExportSerializationError(
            "invalid_int_value",
            "Integer CSV field requires an int value.",
            field_name=field_name,
        )
    return str(raw)


def _to_exact_decimal(raw: object, *, field_name: str) -> Decimal:
    if isinstance(raw, (bool, float)):
        raise ExportSerializationError(
            "invalid_decimal_value",
            "Decimal CSV field must be exact (Decimal, int, or decimal string; never float/bool).",
            field_name=field_name,
        )
    if isinstance(raw, Decimal):
        dec = raw
    elif isinstance(raw, int):
        dec = Decimal(raw)
    elif isinstance(raw, str):
        stripped = raw.strip()
        if not stripped or "_" in stripped:
            raise ExportSerializationError(
                "invalid_decimal_value",
                "Empty or underscore-formatted decimal string is not valid.",
                field_name=field_name,
            )
        try:
            dec = Decimal(stripped)
        except InvalidOperation as exc:
            raise ExportSerializationError(
                "invalid_decimal_value",
                "Malformed decimal value.",
                field_name=field_name,
            ) from exc
    else:
        raise ExportSerializationError(
            "invalid_decimal_value",
            "Unsupported decimal value type.",
            field_name=field_name,
        )
    if not dec.is_finite():
        raise ExportSerializationError(
            "invalid_decimal_value",
            "Decimal value must be finite.",
            field_name=field_name,
        )
    if dec != 0 and abs(dec.adjusted()) > _MAX_DECIMAL_ADJUSTED_EXPONENT:
        raise ExportSerializationError(
            "invalid_decimal_value",
            "Decimal value exceeds supported exact magnitude.",
            field_name=field_name,
        )
    return dec


def _format_decimal(raw: object, *, field_name: str) -> str:
    dec = _to_exact_decimal(raw, field_name=field_name)
    try:
        normalized = dec.normalize()
    except InvalidOperation as exc:
        raise ExportSerializationError(
            "invalid_decimal_value",
            "Decimal value could not be normalized within precision bounds.",
            field_name=field_name,
        ) from exc
    if normalized == 0:
        return "0"
    return format(normalized, "f")


def _format_fixed_two_decimals(raw: object, *, field_name: str, err_code: str) -> str:
    dec = _to_exact_decimal(raw, field_name=field_name)
    try:
        # Never silently round away sub-cent / sub-basis-point precision.
        exponent = dec.normalize().as_tuple().exponent
        if isinstance(exponent, int) and exponent < -2:
            raise ExportSerializationError(
                err_code,
                "Value exceeds exact two-decimal-place precision.",
                field_name=field_name,
            )
        quantized = dec.quantize(_TWO_PLACES)
    except InvalidOperation as exc:
        raise ExportSerializationError(
            err_code,
            "Value exceeds exact two-decimal-place formatting bounds.",
            field_name=field_name,
        ) from exc
    if quantized == 0:
        quantized = Decimal("0.00")
    return format(quantized, "f")


def _parse_iso_date(raw: object, *, field_name: str) -> date:
    if isinstance(raw, datetime):
        raise ExportSerializationError(
            "invalid_date_value",
            "Date-only CSV field must not receive a datetime (never convert date through UTC).",
            field_name=field_name,
        )
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str) and _ISO_DATE_RE.match(raw):
        try:
            return date.fromisoformat(raw)
        except ValueError as exc:
            raise ExportSerializationError(
                "invalid_date_value",
                "Date field must be ISO YYYY-MM-DD.",
                field_name=field_name,
            ) from exc
    raise ExportSerializationError(
        "invalid_date_value",
        "Date field must be date or ISO YYYY-MM-DD string.",
        field_name=field_name,
    )


def _parse_utc_datetime(raw: object, *, field_name: str) -> datetime:
    if isinstance(raw, datetime):
        if raw.tzinfo is None:
            raise ExportSerializationError(
                "invalid_utc_timestamp",
                "UTC timestamp must be timezone-aware.",
                field_name=field_name,
            )
        return raw.astimezone(UTC)
    if isinstance(raw, str):
        assert_safe_text_characters(raw, allow_multiline=False, field_name=field_name)
        normalized = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise ExportSerializationError(
                "invalid_utc_timestamp",
                "Malformed UTC timestamp.",
                field_name=field_name,
            ) from exc
        if parsed.tzinfo is None:
            raise ExportSerializationError(
                "invalid_utc_timestamp",
                "UTC timestamp string must include explicit UTC offset or Z.",
                field_name=field_name,
            )
        return parsed.astimezone(UTC)
    raise ExportSerializationError(
        "invalid_utc_timestamp",
        "UTC timestamp must be datetime or ISO-8601 string.",
        field_name=field_name,
    )


def _format_utc_timestamp(raw: object, *, field_name: str) -> str:
    dt = _parse_utc_datetime(raw, field_name=field_name)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _format_local_datetime(raw: object, *, field_name: str) -> str:
    if isinstance(raw, datetime):
        if raw.tzinfo is not None:
            raise ExportSerializationError(
                "invalid_local_datetime",
                "Local date-time field expects wall-clock naive datetime or local ISO string.",
                field_name=field_name,
            )
        return raw.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(raw, str):
        assert_safe_text_characters(raw, allow_multiline=False, field_name=field_name)
        if raw.endswith("Z") or not _LOCAL_DATETIME_RE.match(raw):
            raise ExportSerializationError(
                "invalid_local_datetime",
                "Local date-time must be YYYY-MM-DDTHH:MM[:SS] without UTC offset or Z.",
                field_name=field_name,
            )
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise ExportSerializationError(
                "invalid_local_datetime",
                "Malformed local date-time string.",
                field_name=field_name,
            ) from exc
        if parsed.tzinfo is not None:
            raise ExportSerializationError(
                "invalid_local_datetime",
                "Local date-time must not include an offset; pair with recorded IANA time_zone.",
                field_name=field_name,
            )
        return parsed.strftime("%Y-%m-%dT%H:%M:%S")
    raise ExportSerializationError(
        "invalid_local_datetime",
        "Local date-time must be naive datetime or local ISO string.",
        field_name=field_name,
    )


def _format_text_like(
    field: ExportFieldDescriptor,
    raw: object,
) -> FormattedCell:
    allow_multiline = field.kind == FieldKind.TEXT
    assert_safe_text_characters(raw, allow_multiline=allow_multiline, field_name=field.name)
    assert isinstance(raw, str)
    if field.kind == FieldKind.TIMEZONE:
        _load_zone(raw, field_name=field.name)

    privacy = check_field_privacy(field, raw)
    if not privacy.allowed:
        assert privacy.violation is not None
        if field.nullable or field.optional_enrichment:
            return FormattedCell(
                value="",
                warnings=(CellWarning(code=privacy.violation.code, field_name=field.name),),
            )
        raise ExportSerializationError(
            privacy.violation.code,
            "Required CSV field failed deterministic privacy boundary.",
            field_name=field.name,
        )

    safe_text = neutralize_formula_cell(raw)
    warnings: list[CellWarning] = []
    if len(safe_text) > EXCEL_MAX_CELL_CHARS:
        warnings.append(CellWarning(code="oversized_cell", field_name=field.name))
    return FormattedCell(value=safe_text, warnings=tuple(warnings))


def _format_scalar_value(field: ExportFieldDescriptor, raw_value: object) -> str:
    kind = field.kind
    if kind == FieldKind.BOOL:
        return _format_bool(raw_value, field_name=field.name)
    if kind == FieldKind.INT:
        return _format_int(raw_value, field_name=field.name)
    if kind == FieldKind.DECIMAL:
        return _format_decimal(raw_value, field_name=field.name)
    if kind == FieldKind.MONEY:
        return _format_fixed_two_decimals(
            raw_value, field_name=field.name, err_code="invalid_money_value"
        )
    if kind == FieldKind.PERCENT:
        return _format_fixed_two_decimals(
            raw_value, field_name=field.name, err_code="invalid_percent_value"
        )
    if kind == FieldKind.DATE:
        return _parse_iso_date(raw_value, field_name=field.name).isoformat()
    if kind == FieldKind.UTC_TIMESTAMP:
        return _format_utc_timestamp(raw_value, field_name=field.name)
    if kind == FieldKind.LOCAL_DATETIME:
        return _format_local_datetime(raw_value, field_name=field.name)
    raise ExportSerializationError(
        "unsupported_field_kind",
        f"Unsupported CSV field kind '{kind}'.",
        field_name=field.name,
    )


def format_field_value(
    field: ExportFieldDescriptor,
    raw_value: object,
    disclosures: DisclosureOptions,
    *,
    is_required_only_row: bool = False,
    is_unsent_draft: bool = False,
) -> FormattedCell:
    """Apply disclosure gating, validation, privacy checks and formula safety to one cell."""
    if not evaluate_field_disclosure(
        field,
        disclosures,
        is_required_only_row=is_required_only_row,
        is_unsent_draft=is_unsent_draft,
    ):
        return FormattedCell(value="")

    if raw_value is None or (isinstance(raw_value, str) and raw_value == ""):
        if not field.nullable:
            raise ExportSerializationError(
                "required_field_missing",
                "Non-nullable CSV field is missing or blank.",
                field_name=field.name,
            )
        return FormattedCell(value="")

    if field.kind in _TEXT_LIKE_KINDS:
        return _format_text_like(field, raw_value)
    return FormattedCell(value=_format_scalar_value(field, raw_value))
