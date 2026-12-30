"""Slice A5 tests: streaming CSV serializer, field policies, malicious cells & round trips."""

from __future__ import annotations

import csv
from datetime import UTC, date, datetime
from decimal import Decimal
import io

import pytest

from app.modules.exports.domain.contract_v1 import (
    DATASETS_V1,
    SUMMARY_COLUMNS,
)
from app.modules.exports.domain.csv_serializer import (
    UTF8_BOM,
    PackageByteBudget,
    StreamingCsvDatasetWriter,
    serialize_inventory_csv,
)
from app.modules.exports.domain.formatting import (
    EXCEL_MAX_CELL_CHARS,
    ExportSerializationError,
    derive_last_included_on,
    format_basis_points_percent,
    format_field_value,
    format_local_datetime_from_utc,
    format_usd_cents,
    neutralize_formula_cell,
)
from app.modules.exports.domain.models import (
    DisclosureOptions,
    ExportFieldDescriptor,
    FieldKind,
    FieldSensitivity,
)

DATASET_BY_KEY_V1 = {item.key: item for item in DATASETS_V1}


def _independent_rfc4180_parse(raw_bytes: bytes) -> list[list[str]]:
    """Independent strict RFC 4180 state-machine parser requiring UTF-8 BOM & CRLF endings."""
    assert raw_bytes.startswith(UTF8_BOM), "CSV must start with UTF-8 BOM"
    text = raw_bytes[len(UTF8_BOM) :].decode("utf-8")
    assert text.endswith("\r\n"), "CSV must terminate with CRLF"

    rows: list[list[str]] = []
    row: list[str] = []
    buf: list[str] = []
    in_quotes = False
    field_start = True
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_quotes:
            if ch == '"':
                if i + 1 < n and text[i + 1] == '"':
                    buf.append('"')
                    i += 2
                    continue
                in_quotes = False
                i += 1
                continue
            buf.append(ch)
            i += 1
            continue

        if field_start and ch == '"':
            in_quotes = True
            field_start = False
            i += 1
            continue
        if ch == ",":
            row.append("".join(buf))
            buf.clear()
            field_start = True
            i += 1
            continue
        if ch == "\r":
            assert i + 1 < n and text[i + 1] == "\n", "Bare CR outside quoted field"
            row.append("".join(buf))
            buf.clear()
            rows.append(row)
            row = []
            field_start = True
            i += 2
            continue
        assert ch != "\n", "Bare LF outside quoted field"
        buf.append(ch)
        field_start = False
        i += 1

    assert not in_quotes, "Unclosed quoted CSV field"
    assert not buf and not row, "Trailing unclosed CSV record"
    return rows


def test_wire_format_bom_crlf_zero_rows_and_independent_rfc4180_round_trip() -> None:
    desc = DATASET_BY_KEY_V1["portfolio/properties"]
    # 1. Zero-row dataset produces valid BOM + exact frozen header row + CRLF.
    empty_buf = io.BytesIO()
    empty_writer = StreamingCsvDatasetWriter(desc, empty_buf, DisclosureOptions())
    empty_stats = empty_writer.finish()
    assert empty_stats.row_count == 0
    assert empty_buf.getvalue().startswith(UTF8_BOM)
    assert empty_buf.getvalue().endswith(b"\r\n")
    assert _independent_rfc4180_parse(empty_buf.getvalue()) == [list(desc.column_names)]

    # 2. Representative rows with Unicode, embedded quotes, commas, leading zeros, multiline notes.
    buf = io.BytesIO()
    writer = StreamingCsvDatasetWriter(desc, buf, DisclosureOptions(include_private_notes=True))
    writer.write_row(
        {
            "property_id": "11111111-1111-4111-8111-111111111111",
            "display_name": 'Oak "North", Suite 4 — Résidence',
            "property_type": "single_family_home",
            "inventory_layout": "single_space",
            "address_line_1": "00120 Oak St, Apt 2",
            "address_line_2": None,
            "city": "Boston",
            "region": "MA",
            "postal_code": "02108",
            "country_code": "US",
            "time_zone": "America/New_York",
            "local_date_at_export": date(2026, 12, 29),
            "status": "active",
            "archived_at_utc": None,
            "notes": 'Gate code: 0042\nRing "bell", twice.\r\nSecond line.',
        }
    )
    stats = writer.finish()
    assert stats.row_count == 1
    assert stats.warning_count == 0

    raw = buf.getvalue()
    # Compare stdlib csv.reader AND independent RFC 4180 parser.
    indep = _independent_rfc4180_parse(raw)
    stdlib = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
    assert indep == stdlib
    assert indep[0] == list(desc.column_names)
    assert indep[1][1] == 'Oak "North", Suite 4 — Résidence'
    assert indep[1][8] == "02108"  # leading zero preserved
    assert indep[1][14] == 'Gate code: 0042\nRing "bell", twice.\r\nSecond line.'


def test_typed_field_formatters_dates_dst_money_percent_and_bool() -> None:
    opts = DisclosureOptions()
    # BOOL
    f_bool = ExportFieldDescriptor("flag", FieldKind.BOOL, nullable=False)
    assert format_field_value(f_bool, True, opts).value == "TRUE"
    assert format_field_value(f_bool, False, opts).value == "FALSE"
    with pytest.raises(ExportSerializationError) as exc_b:
        format_field_value(f_bool, 1, opts)
    assert exc_b.value.code == "invalid_bool_value"

    # INT rejects bool
    f_int = ExportFieldDescriptor("n", FieldKind.INT, nullable=False)
    assert format_field_value(f_int, 0, opts).value == "0"
    assert format_field_value(f_int, -12, opts).value == "-12"
    with pytest.raises(ExportSerializationError) as exc_i:
        format_field_value(f_int, True, opts)
    assert exc_i.value.code == "invalid_int_value"

    # MONEY: exact 2 decimals, visible 0.00, negative stays numeric (NO leading apostrophe!), rejects float & >2dp
    assert format_usd_cents(0) == "0.00"
    assert format_usd_cents(100_000) == "1000.00"
    assert format_usd_cents(-40_000) == "-400.00"
    f_money = ExportFieldDescriptor("amt", FieldKind.MONEY, nullable=True)
    assert format_field_value(f_money, Decimal("-400"), opts).value == "-400.00"
    assert format_field_value(f_money, Decimal("-0.00"), opts).value == "0.00"
    assert format_field_value(f_money, None, opts).value == ""
    with pytest.raises(ExportSerializationError) as exc_m1:
        format_field_value(f_money, 12.34, opts)
    assert exc_m1.value.code == "invalid_decimal_value"
    with pytest.raises(ExportSerializationError) as exc_m2:
        format_field_value(f_money, Decimal("12.345"), opts)
    assert exc_m2.value.code == "invalid_money_value"

    # PERCENT: 6000 bps -> 60.00
    assert format_basis_points_percent(6000) == "60.00"
    assert format_basis_points_percent(3333) == "33.33"
    f_pct = ExportFieldDescriptor("share_percent", FieldKind.PERCENT, nullable=True)
    assert format_field_value(f_pct, Decimal("60"), opts).value == "60.00"

    # DATE: never converts datetime through UTC; inclusive last_included_on handles leap year & open end
    f_date = ExportFieldDescriptor("d", FieldKind.DATE, nullable=False)
    assert format_field_value(f_date, date(2024, 3, 1), opts).value == "2024-03-01"
    assert derive_last_included_on(date(2024, 3, 1)) == "2024-02-29"
    assert derive_last_included_on("2026-01-01") == "2025-12-31"
    assert derive_last_included_on(None) is None
    with pytest.raises(ExportSerializationError) as exc_d:
        format_field_value(f_date, datetime(2026, 1, 1, tzinfo=UTC), opts)
    assert exc_d.value.code == "invalid_date_value"

    # UTC_TIMESTAMP & LOCAL_DATETIME across DST spring-forward and fall-back transitions
    f_utc = ExportFieldDescriptor("ts", FieldKind.UTC_TIMESTAMP, nullable=False)
    assert format_field_value(f_utc, datetime(2026, 3, 8, 9, 30, tzinfo=UTC), opts).value == (
        "2026-03-08T09:30:00Z"
    )
    with pytest.raises(ExportSerializationError):
        format_field_value(f_utc, "2026-03-08T09:30:00", opts)  # naive rejected

    # 2026-03-08 America/Los_Angeles springs forward at 02:00 PST (10:00Z -> 03:00 PDT)
    assert format_local_datetime_from_utc("2026-03-08T09:30:00Z", "America/Los_Angeles") == (
        "2026-03-08T01:30:00"
    )
    assert format_local_datetime_from_utc("2026-03-08T10:30:00Z", "America/Los_Angeles") == (
        "2026-03-08T03:30:00"
    )
    # 2026-11-01 America/Los_Angeles falls back (08:30Z = 01:30 PDT, 09:30Z = 01:30 PST)
    assert format_local_datetime_from_utc("2026-11-01T08:30:00Z", "America/Los_Angeles") == (
        "2026-11-01T01:30:00"
    )
    assert format_local_datetime_from_utc("2026-11-01T09:30:00Z", "America/Los_Angeles") == (
        "2026-11-01T01:30:00"
    )

    f_local = ExportFieldDescriptor("loc", FieldKind.LOCAL_DATETIME, nullable=False)
    assert format_field_value(f_local, "2026-03-08T03:30:00", opts).value == "2026-03-08T03:30:00"
    with pytest.raises(ExportSerializationError) as exc_loc:
        format_field_value(f_local, "2026-03-08T03:30:00Z", opts)
    assert exc_loc.value.code == "invalid_local_datetime"

    f_tz = ExportFieldDescriptor("tz", FieldKind.TIMEZONE, nullable=False)
    assert format_field_value(f_tz, "America/Los_Angeles", opts).value == "America/Los_Angeles"
    with pytest.raises(ExportSerializationError) as exc_tz:
        format_field_value(f_tz, "Mars/Olympus_Mons", opts)
    assert exc_tz.value.code == "invalid_timezone"


@pytest.mark.parametrize(
    "payload",
    [
        "=cmd|' /C calc'!A0",
        "+1-555-0100",
        "-1+1",
        "@SUM(A1:A2)",
        '   =HYPERLINK("http://evil.example")',
        "\u00a0\u200b=1+1",
        "\ufeff+2+2",
        "\u202e@SUM(1,2)",
        "\uff1d1+1",  # full-width =
        "\uff0b1+1",  # full-width +
        "\uff0d1+1",  # full-width -
        "\uff20SUM(1)",  # full-width @
        "\ufe661+1",  # small form =
        "\u22121+1",  # Unicode minus sign
        "\tHarmless after tab",
        "\rHarmless after CR",
        "\nHarmless after LF",
        "\u200b\tZWSP then tab",
        "  \tSpaces then tab",
        "\n=1+1",
    ],
)
def test_malicious_formula_cells_prefixed_without_normalizing_source(payload: str) -> None:
    neutralized = neutralize_formula_cell(payload)
    # Always prefixed with ASCII apostrophe while preserving original source text verbatim!
    assert neutralized == f"'{payload}"
    # Round-trip through CSV writer & independent parser preserves exact neutralized cell.
    desc = DATASET_BY_KEY_V1["people/parties"]
    buf = io.BytesIO()
    writer = StreamingCsvDatasetWriter(desc, buf, DisclosureOptions())
    writer.write_row(
        {
            "party_id": "22222222-2222-4222-8222-222222222222",
            "party_kind": "person",
            "display_name": payload,
            "status": "active",
            "archived_at_utc": None,
        }
    )
    writer.finish()
    parsed = _independent_rfc4180_parse(buf.getvalue())
    assert parsed[1][2] == f"'{payload}"


def test_delimiter_quote_breakouts_and_negative_money_numeric_preservation() -> None:
    # 1. Delimiter/quote breakouts and embedded newlines round-trip cleanly as single cells.
    parties = DATASET_BY_KEY_V1["people/parties"]
    breakouts = [
        "\",=cmd|' /C calc'!A0",
        ",=1+1",
        'Alice",=HYPERLINK("http://evil.example")',
        "Line 1\r\n=SUM(A1:A2)",
        "Line 1\n+2+2",
    ]
    buf = io.BytesIO()
    writer = StreamingCsvDatasetWriter(parties, buf, DisclosureOptions())
    for idx, text in enumerate(breakouts):
        writer.write_row(
            {
                "party_id": f"22222222-2222-4222-8222-22222222220{idx}",
                "party_kind": "person",
                "display_name": text,
                "status": "active",
                "archived_at_utc": None,
            }
        )
    writer.finish()
    raw = buf.getvalue()
    indep = _independent_rfc4180_parse(raw)
    stdlib = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
    assert indep == stdlib
    assert len(indep) == 1 + len(breakouts)
    for idx, text in enumerate(breakouts):
        assert len(indep[idx + 1]) == len(parties.column_names)
        assert indep[idx + 1][2] == text

    # 2. Typed negative money stays numeric (-400.00), whereas text "-400.00" is apostrophe-prefixed.
    money_desc = DATASET_BY_KEY_V1["money/financial_activity"]
    m_buf = io.BytesIO()
    m_writer = StreamingCsvDatasetWriter(
        money_desc, m_buf, DisclosureOptions(include_private_notes=True)
    )
    m_writer.write_row(
        {
            "record_type": "deposit_transfer",
            "record_id": "33333333-3333-4333-8333-333333333333",
            "activity_type": "deposit_transfer",
            "status": "active",
            "activity_on": date(2026, 12, 1),
            "time_zone": "America/Los_Angeles",
            "local_date_at_export": date(2026, 12, 29),
            "description": "-400.00",
            "currency_code": "USD",
            "net_movement": Decimal("0.00"),
            "noncash_amount": Decimal("400.00"),
            "deposit_obligation": Decimal("-400.00"),
            "destination_deposit_obligation": Decimal("400.00"),
            "coverage_status": "complete",
        }
    )
    m_writer.finish()
    m_parsed = _independent_rfc4180_parse(m_buf.getvalue())
    m_row = dict(zip(m_parsed[0], m_parsed[1], strict=True))
    assert m_row["deposit_obligation"] == "-400.00"
    assert m_row["net_movement"] == "0.00"
    assert m_row["description"] == "'-400.00"


def test_unsent_communication_draft_content_intersection() -> None:
    comms = DATASET_BY_KEY_V1["communications/communications"]
    base_row = {
        "communication_id": "44444444-4444-4444-8444-444444444444",
        "direction": "outbound",
        "channel": "email",
        "status": "draft",
        "occurred_at_utc": "2026-12-29T18:00:00Z",
        "occurred_local": "2026-12-29T10:00:00",
        "time_zone": "America/Los_Angeles",
        "recorded_at_utc": "2026-12-29T18:00:00Z",
        "subject": "Draft notice",
        "body": "Secret unsent body",
    }
    # Drafts ON + Content OFF -> subject & body blanked.
    buf1 = io.BytesIO()
    w1 = StreamingCsvDatasetWriter(
        comms, buf1, DisclosureOptions(include_unsent_communication_drafts=True)
    )
    w1.write_row(base_row, is_unsent_draft=True)
    w1.finish()
    r1 = dict(zip(*_independent_rfc4180_parse(buf1.getvalue()), strict=True))
    assert r1["subject"] == ""
    assert r1["body"] == ""

    # Drafts ON + Content ON -> subject & body included.
    buf2 = io.BytesIO()
    w2 = StreamingCsvDatasetWriter(
        comms,
        buf2,
        DisclosureOptions(
            include_unsent_communication_drafts=True, include_communication_content=True
        ),
    )
    w2.write_row(base_row, is_unsent_draft=True)
    w2.finish()
    r2 = dict(zip(*_independent_rfc4180_parse(buf2.getvalue()), strict=True))
    assert r2["subject"] == "Draft notice"
    assert r2["body"] == "Secret unsent body"


def test_invalid_binary_and_control_characters_rejected_without_echoing_payload() -> None:
    opts = DisclosureOptions()
    f_text = ExportFieldDescriptor("notes", FieldKind.TEXT, nullable=True)
    f_id = ExportFieldDescriptor("id", FieldKind.ID, nullable=False)

    secret_marker = "SECRET_MARKER_DO_NOT_ECHO"
    bad_inputs: list[tuple[ExportFieldDescriptor, object, str]] = [
        (f_text, b"\x89PNG\r\n" + secret_marker.encode(), "invalid_binary_or_type"),
        (f_text, f"hello\x00{secret_marker}", "invalid_control_data"),
        (f_text, f"bell\x07{secret_marker}", "invalid_control_data"),
        (f_text, f"del\x7f{secret_marker}", "invalid_control_data"),
        (f_text, f"c1\x85{secret_marker}", "invalid_control_data"),
        (f_text, f"surrogate\ud800{secret_marker}", "invalid_control_data"),
        (f_id, f"line1\n{secret_marker}", "invalid_control_data"),
        (f_id, f"tab\t{secret_marker}", "invalid_control_data"),
    ]
    for field_desc, bad_val, expected_code in bad_inputs:
        with pytest.raises(ExportSerializationError) as exc:
            format_field_value(field_desc, bad_val, opts)
        assert exc.value.code == expected_code
        assert secret_marker not in str(exc.value)


def test_disclosures_required_only_rows_privacy_warnings_and_oversized_cells() -> None:
    # 1. Required-only parent row blanks unrelated non-nullable columns (e.g. address_line_1).
    props = DATASET_BY_KEY_V1["portfolio/properties"]
    buf = io.BytesIO()
    writer = StreamingCsvDatasetWriter(props, buf, DisclosureOptions(include_private_notes=True))
    writer.write_row(
        {
            "property_id": "11111111-1111-4111-8111-111111111111",
            "display_name": "Oak House",
            "property_type": "single_family_home",
            "inventory_layout": "single_space",
            "address_line_1": "100 Oak St",
            "city": "Portland",
            "country_code": "US",
            "time_zone": "America/Los_Angeles",
            "local_date_at_export": date(2026, 12, 29),
            "status": "active",
            "notes": "Private note hidden on required-only row",
        },
        is_required_only_row=True,
    )
    writer.finish()
    parsed = _independent_rfc4180_parse(buf.getvalue())
    row_map = dict(zip(parsed[0], parsed[1], strict=True))
    assert row_map["property_id"] == "11111111-1111-4111-8111-111111111111"
    assert row_map["display_name"] == "Oak House"
    assert row_map["status"] == "active"
    assert row_map["address_line_1"] == ""
    assert row_map["notes"] == ""

    # 2. Optional field privacy violation omits value + records warning; required field fails dataset.
    opt_field = ExportFieldDescriptor(
        "notes", FieldKind.TEXT, sensitivity=FieldSensitivity.PRIVATE_NOTE, nullable=True
    )
    res_opt = format_field_value(
        opt_field,
        "SSN: 123-45-6789",
        DisclosureOptions(include_private_notes=True),
    )
    assert res_opt.value == ""
    assert len(res_opt.warnings) == 1
    assert res_opt.warnings[0].code == "prohibited_official_identifier"

    req_field = ExportFieldDescriptor("display_name", FieldKind.TEXT, nullable=False)
    with pytest.raises(ExportSerializationError) as exc_req:
        format_field_value(req_field, "SSN: 123-45-6789", DisclosureOptions())
    assert exc_req.value.code == "prohibited_official_identifier"
    assert "123-45-6789" not in str(exc_req.value)

    # 3. Oversized cell (>32,767 chars) retains complete value AND emits oversized_cell warning.
    huge_text = "A" * (EXCEL_MAX_CELL_CHARS + 25)
    res_huge = format_field_value(
        opt_field, huge_text, DisclosureOptions(include_private_notes=True)
    )
    assert len(res_huge.value) == EXCEL_MAX_CELL_CHARS + 25
    assert [w.code for w in res_huge.warnings] == ["oversized_cell"]


def test_row_bound_byte_budget_undeclared_columns_and_inventory_csv() -> None:
    parties = DATASET_BY_KEY_V1["people/parties"]
    sample_row = {
        "party_id": "22222222-2222-4222-8222-222222222222",
        "party_kind": "person",
        "display_name": "Alice",
        "status": "active",
        "archived_at_utc": None,
    }

    # 1. Per-CSV row bound (including header) fails explicitly without silent truncation.
    w_rows = StreamingCsvDatasetWriter(
        parties, io.BytesIO(), DisclosureOptions(), max_rows_including_header=3
    )
    w_rows.write_row(sample_row)
    w_rows.write_row(sample_row)
    with pytest.raises(ExportSerializationError) as exc_rows:
        w_rows.write_row(sample_row)
    assert exc_rows.value.code == "csv_row_limit_exceeded"

    # 2. Cumulative PackageByteBudget fails explicitly when exceeded.
    budget = PackageByteBudget(max_bytes=120)
    w_bytes = StreamingCsvDatasetWriter(
        parties, io.BytesIO(), DisclosureOptions(), byte_budget=budget
    )
    w_bytes.write_row(sample_row)
    with pytest.raises(ExportSerializationError) as exc_bytes:
        w_bytes.write_row(sample_row)
    assert exc_bytes.value.code == "uncompressed_size_limit_exceeded"

    # 3. Undeclared extra columns fail closed.
    w_extra = StreamingCsvDatasetWriter(parties, io.BytesIO(), DisclosureOptions())
    with pytest.raises(ExportSerializationError) as exc_extra:
        w_extra.write_row({**sample_row, "secret_extra_col": "boom"})
    assert exc_extra.value.code == "undeclared_column"

    # 4. export_summary.csv serialization matches frozen SUMMARY_COLUMNS & RFC 4180 round-trip.
    inv_buf = io.BytesIO()
    inv_bytes = serialize_inventory_csv(
        [
            {
                "dataset": "portfolio/properties",
                "category": "portfolio",
                "selection": "selected",
                "status": "included",
                "row_count": 0,
                "file": "portfolio/properties.csv",
                "reason_code": None,
                "warning_count": 0,
            },
            {
                "dataset": "money/financial_activity",
                "category": "money",
                "selection": "selected",
                "status": "failed",
                "row_count": None,
                "file": None,
                "reason_code": "money_reconciliation_failed",
                "warning_count": 0,
            },
        ],
        inv_buf,
    )
    assert inv_bytes == len(inv_buf.getvalue())
    parsed_inv = _independent_rfc4180_parse(inv_buf.getvalue())
    assert parsed_inv[0] == list(SUMMARY_COLUMNS)
    assert parsed_inv[1] == [
        "portfolio/properties",
        "portfolio",
        "selected",
        "included",
        "0",
        "portfolio/properties.csv",
        "",
        "0",
    ]
    assert parsed_inv[2] == [
        "money/financial_activity",
        "money",
        "selected",
        "failed",
        "",
        "",
        "money_reconciliation_failed",
        "0",
    ]


def test_a5_review_regressions_cards_decimals_dates_fillers_poisoning_and_inventory() -> None:
    opts = DisclosureOptions()

    # A5-01: All-digit UUID is allowed, while hyphen/label-adjacent Luhn card numbers are blocked.
    f_id = ExportFieldDescriptor("property_id", FieldKind.ID, nullable=False)
    assert format_field_value(f_id, "11111111-1111-4111-8111-111111111111", opts).value == (
        "11111111-1111-4111-8111-111111111111"
    )
    f_text = ExportFieldDescriptor("notes", FieldKind.TEXT, nullable=True)
    for leaky_card in (
        "CC-4111-1111-1111-1111",
        "4111-1111-1111-1111-08/29",
        "Pay-4111111111111111",
        "Visa4111111111111111",
    ):
        res = format_field_value(f_text, leaky_card, opts)
        assert res.value == ""
        assert [w.code for w in res.warnings] == ["prohibited_bank_or_card_data"]

    # A5-02: Huge decimals and underscore literals raise non-PII ExportSerializationError.
    f_money = ExportFieldDescriptor("amt", FieldKind.MONEY, nullable=True)
    f_dec = ExportFieldDescriptor("qty", FieldKind.DECIMAL, nullable=True)
    for bad_num in (Decimal("1e30"), "1e30", "1_000.00"):
        with pytest.raises(ExportSerializationError) as exc_m:
            format_field_value(f_money, bad_num, opts)
        assert exc_m.value.code == "invalid_decimal_value"
        assert "1_000" not in str(exc_m.value)
    with pytest.raises(ExportSerializationError):
        format_field_value(f_dec, "1e50000", opts)

    # A5-03: Strict YYYY-MM-DD date, local datetime time component, and Hangul filler + tab.
    f_date = ExportFieldDescriptor("d", FieldKind.DATE, nullable=False)
    with pytest.raises(ExportSerializationError) as exc_week:
        format_field_value(f_date, "2026-W01-1", opts)
    assert exc_week.value.code == "invalid_date_value"

    f_local = ExportFieldDescriptor("loc", FieldKind.LOCAL_DATETIME, nullable=False)
    with pytest.raises(ExportSerializationError) as exc_dt:
        format_field_value(f_local, "2026-03-08", opts)
    assert exc_dt.value.code == "invalid_local_datetime"

    assert neutralize_formula_cell("\u3164\tHarmless") == "'\u3164\tHarmless"

    # A5-04: Writer poisons itself after write_row failure and rejects finish().
    parties = DATASET_BY_KEY_V1["people/parties"]
    sample = {
        "party_id": "22222222-2222-4222-8222-222222222222",
        "party_kind": "person",
        "display_name": "Alice",
        "status": "active",
        "archived_at_utc": None,
    }
    w_poison = StreamingCsvDatasetWriter(parties, io.BytesIO(), opts, max_rows_including_header=2)
    w_poison.write_row(sample)
    with pytest.raises(ExportSerializationError) as exc_lim:
        w_poison.write_row(sample)
    assert exc_lim.value.code == "csv_row_limit_exceeded"
    with pytest.raises(ExportSerializationError) as exc_fin:
        w_poison.finish()
    assert exc_fin.value.code == "writer_failed"

    # A5-04: Inventory CSV enforces contract invariants on selection, status, counts & file path.
    bad_inventory_rows = [
        {
            "dataset": "portfolio/properties",
            "category": "portfolio",
            "selection": "bogus",
            "status": "included",
            "row_count": 0,
            "file": "portfolio/properties.csv",
            "reason_code": None,
            "warning_count": 0,
        },
        {
            "dataset": "portfolio/properties",
            "category": "portfolio",
            "selection": "selected",
            "status": "included",
            "row_count": None,
            "file": "portfolio/properties.csv",
            "reason_code": None,
            "warning_count": 0,
        },
        {
            "dataset": "portfolio/properties",
            "category": "portfolio",
            "selection": "selected",
            "status": "failed",
            "row_count": 5,
            "file": None,
            "reason_code": "err",
            "warning_count": 0,
        },
        {
            "dataset": "portfolio/properties",
            "category": "portfolio",
            "selection": "selected",
            "status": "failed",
            "row_count": None,
            "file": "portfolio/properties.csv",
            "reason_code": "err",
            "warning_count": 0,
        },
        {
            "dataset": "portfolio/properties",
            "category": "portfolio",
            "selection": "selected",
            "status": "included",
            "row_count": 0,
            "file": "portfolio/properties.csv",
            "reason_code": None,
            "warning_count": -1,
        },
    ]
    for bad_row in bad_inventory_rows:
        with pytest.raises(ExportSerializationError) as exc_inv:
            serialize_inventory_csv([bad_row], io.BytesIO())
        assert exc_inv.value.code == "invalid_inventory_row"
