import unittest
from datetime import date, timedelta
from unittest import mock

from exp_finder import report
from exp_finder.report import add_months, build_loans, emi_formula, monthly_total

TODAY = date(2026, 12, 18)


def row(day, kind="booking", lender="ICICI Bank", card="", loan_ref="", emi=None, principal=None, rate=None,
        tenure=None, first_emi="", account="me@gmail.com"):
    return {"date": f"{day}T10:00:00+00:00", "kind": kind, "lender": lender, "card_ref": card,
            "loan_ref": loan_ref, "emi": emi, "principal": principal, "rate": rate, "tenure": tenure,
            "first_emi": first_emi, "outstanding": None, "remaining": None, "due": "", "account": account}


class ReportTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(report, "_today", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_duplicates_and_follow_up_letters_merge_into_one_loan(self):
        rows = [row("2026-11-10", card="7001", principal=170000)] * 3 + [
            row("2026-11-12", card="7001"),  # KFS letter, no amount
            row("2026-11-18", card="7001", principal=170000),
        ]
        loans = build_loans(rows)
        self.assertEqual(len(loans), 1)
        self.assertEqual(loans[0].email_count, 5)
        self.assertEqual(loans[0].id, "icici-card7001-170000")

    def test_card_less_follow_up_joins_recent_booking(self):
        loans = build_loans([row("2026-11-10", card="7001", principal=170000),
                             row("2026-11-12")])  # customer-care reply: no card, no amount
        self.assertEqual(len(loans), 1)
        self.assertEqual(loans[0].email_count, 2)

    def test_two_conversions_same_day_stay_separate(self):
        loans = build_loans([row("2026-06-17", card="5003", principal=17280.5),
                             row("2026-06-17", card="5003", principal=93573.34)])
        self.assertEqual(len(loans), 2)

    def test_booking_end_date_and_status(self):
        active = row("2026-11-19", lender="SBI Card", principal=41873.89, rate=17, tenure=6, emi=7408.17,
                     first_emi="2026-12-01")
        finished = row("2025-01-05", lender="SBI Card", principal=20000, rate=16, tenure=6, emi=3500,
                       first_emi="2025-02-01")
        loans = {l.principal: l for l in build_loans([finished, active])}
        self.assertEqual(loans[41873.89].end, date(2027, 5, 1))
        self.assertEqual(loans[41873.89].status, "active")
        self.assertEqual(loans[41873.89].emis_left, 5)
        self.assertEqual(loans[20000].status, "finished")
        self.assertEqual(monthly_total(list(loans.values())), 7408.17)

    def test_emi_is_computed_when_missing(self):
        (loan,) = build_loans([row("2026-12-01", principal=100000, rate=12, tenure=12)])
        self.assertEqual(loan.emi_source, "computed")
        self.assertAlmostEqual(loan.emi, 8884.88, places=1)
        self.assertEqual(loan.status, "active")

    def test_booking_without_tenure_needs_checking(self):
        (loan,) = build_loans([row("2026-10-05", lender="CRED cash", principal=800000)])
        self.assertEqual(loan.status, "check")
        self.assertTrue(loan.needs_emi)
        self.assertEqual(monthly_total([loan]), 0)

    def test_override_fills_emi_and_tenure(self):
        overrides = {"cred-800000": {"emi": 27700, "tenure": 36, "first_emi": "2026-11-05"}}
        (loan,) = build_loans([row("2026-10-05", lender="CRED cash", principal=800000)], overrides)
        self.assertEqual((loan.emi, loan.emi_source, loan.status), (27700, "manual", "active"))
        self.assertEqual(loan.end, date(2029, 10, 5))
        self.assertEqual(monthly_total([loan]), 27700)

    def test_override_principal_keeps_id(self):
        (loan,) = build_loans([row("2026-11-24", lender="HDFC Bank", card="5447")],
                              {"hdfc-card5447-2026-11": {"principal": 10028, "emi": 915, "tenure": 12,
                                                         "first_emi": "2026-12-12"}})
        self.assertEqual(loan.id, "hdfc-card5447-2026-11")
        self.assertEqual((loan.principal, loan.end), (10028, date(2027, 11, 12)))

    def test_override_can_close_a_loan(self):
        (loan,) = build_loans([row("2026-06-02", card="5003", principal=76298.71)],
                              {"icici-card5003-76299": {"status": "closed"}})
        self.assertEqual(loan.status, "closed")

    def test_closure_attaches_to_existing_card_loan(self):
        loans = build_loans([row("2025-10-27", lender="Axis Bank", card="5832", principal=100000),
                             row("2026-10-29", kind="closed", lender="Axis Bank", card="5832")])
        self.assertEqual(len(loans), 1)
        self.assertEqual(loans[0].status, "closed")

    def test_loan_account_reminders_group_by_number_and_go_stale(self):
        old = (TODAY - timedelta(days=120)).isoformat()
        loans = build_loans([row(old, kind="loan", lender="Home Credit", loan_ref="5667", emi=1999),
                             row(old, kind="loan", lender="Home Credit", loan_ref="5667", emi=1999)])
        self.assertEqual(len(loans), 1)
        self.assertEqual(loans[0].status, "inactive?")
        self.assertEqual(monthly_total(loans), 0)

    def test_helpers(self):
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2026, 11, 15), 3), date(2027, 2, 15))
        self.assertAlmostEqual(emi_formula(120000, 0, 12), 10000)


if __name__ == "__main__":
    unittest.main()
