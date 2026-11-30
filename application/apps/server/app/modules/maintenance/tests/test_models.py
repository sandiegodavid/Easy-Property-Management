from unittest import TestCase

from app.modules.maintenance.domain.models import (
    AppointmentCreate,
    CostCreate,
    IssueCreate,
    MaintenanceError,
    ReporterAttribution,
)


class MaintenanceCommandTests(TestCase):
    property_id = "00000000-0000-4000-8000-000000000001"

    def test_issue_normalizes_and_requires_other_detail(self):
        reporter = ReporterAttribution("manager", "local_operator")
        item = IssueCreate(
            self.property_id,
            None,
            "  Leak ",
            "  Water under sink ",
            "plumbing",
            None,
            "high",
            "2026-09-20T10:00:00-07:00",
            reporter,
        )
        self.assertEqual(item.summary, "Leak")
        with self.assertRaises(MaintenanceError):
            IssueCreate(
                self.property_id,
                None,
                "x",
                "x",
                "other",
                None,
                "normal",
                "2026-09-20T10:00:00+00:00",
                reporter,
            )

    def test_appointment_and_cost_invariants(self):
        appointment = AppointmentCreate(
            "2027-05-01T10:00:00-04:00", None, "visit", scheduled_timezone="America/New_York"
        )
        self.assertEqual("2027-05-01T14:00:00+00:00", appointment.starts_at_utc)
        self.assertIsNone(appointment.ends_at_utc)
        with self.assertRaises(MaintenanceError):
            AppointmentCreate(
                "2027-05-01T10:00:00Z", None, "visit", scheduled_timezone="not/a-zone"
            )
        with self.assertRaises(MaintenanceError):
            AppointmentCreate("2026-09-20T10:00:00+00:00", "2026-09-20T10:00:00+00:00", "visit")
        self.assertEqual(
            CostCreate("operator_estimate", "Plumber", "12.34", "2026-09-20").amount, 1234
        )
        self.assertEqual(
            CostCreate("operator_estimate", "Plumber", "12", "2026-09-20").amount, 1200
        )
        self.assertEqual(
            CostCreate("operator_estimate", "Plumber", "12.3", "2026-09-20").amount, 1230
        )
        self.assertEqual(
            CostCreate("operator_estimate", "Plumber", "$1,200.50", "2026-09-20").amount, 120050
        )
        with self.assertRaises(MaintenanceError):
            CostCreate("operator_estimate", "Plumber", "12.345", "2026-09-20")
        with self.assertRaises(MaintenanceError):
            CostCreate("operator_estimate", "Plumber", "12,50", "2026-09-20")
        with self.assertRaises(MaintenanceError):
            CostCreate("operator_estimate", "Plumber", "0", "2026-09-20")
        with self.assertRaises(MaintenanceError):
            CostCreate("operator_estimate", "Plumber", "12.00", "2026-09-20T12:30:00")

    def test_local_operator_cannot_claim_historical_party_selection(self):
        with self.assertRaises(MaintenanceError):
            ReporterAttribution(
                "manager",
                "local_operator",
                historical_selection_confirmed=True,
                historical_selection_reason="Past operator record",
            )
