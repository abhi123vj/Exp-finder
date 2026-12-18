import unittest

from exp_finder.extractor import extract, find_loan_ref, parse_amount, parse_loose_date


def ex(text, subject="", name="HDFC Bank", addr="alerts@hdfcbank.net"):
    return extract(name, addr, subject, text)


class LoanAccountMails(unittest.TestCase):
    def test_emi_reminder(self):
        r = ex("Dear Customer, your EMI of Rs. 12,345.00 for Loan Account No. XXXXXX7890 is due on 05-Jan-2027.",
               subject="EMI reminder")
        self.assertEqual(r.kind, "loan")
        self.assertEqual(r.emi, 12345.0)
        self.assertEqual(r.loan_ref, "7890")
        self.assertTrue(r.due.startswith("05-Jan-2027"))
        self.assertEqual(r.lender, "HDFC Bank")

    def test_table_layout_from_html(self):
        text = ("Loan Account Number 123456781234 EMI Amount ₹ 8,500 Principal Outstanding ₹ 2,40,000 "
                "Balance Tenure (in months) 30 Due Date 10/01/2027")
        r = ex(text, name="Bajaj Finserv", addr="noreply@bajajfinserv.in")
        self.assertEqual((r.lender, r.emi, r.outstanding, r.remaining, r.loan_ref),
                         ("Bajaj Finserv", 8500, 240000, 30, "1234"))
        self.assertIsNone(r.tenure, "balance tenure is what's left, not the full tenure")

    def test_amount_before_keyword_and_inr(self):
        r = ex("INR 4,200 has been debited from your account towards your EMI for loan a/c ****5521.")
        self.assertEqual((r.emi, r.loan_ref), (4200, "5521"))

    def test_closed_loan(self):
        r = ex("Your loan account XXXX4321 has been closed. No Dues Certificate attached.")
        self.assertEqual((r.kind, r.loan_ref), ("closed", "4321"))

    def test_closed_with_number_in_between(self):
        self.assertEqual(ex("Your loan account XXXX1111 has been closed").kind, "closed")

    def test_bounce_is_overdue(self):
        r = ex("Your EMI of Rs 6,000 for loan account 99887766 has bounced. Please pay immediately.")
        self.assertEqual((r.kind, r.emi), ("overdue", 6000))

    def test_word_ending_in_rs_is_not_currency(self):
        r = ex("EMI is processed within 24 hours 5000 for loan 12345678. EMI Rs 3,000")
        self.assertEqual(r.emi, 3000)


class CardEmiAndBookingMails(unittest.TestCase):
    def test_merchant_emi_booking(self):
        text = ("Thank you for booking the SBI Card Merchant EMI facility. Transaction Amount: Rs. 41,873.89 "
                "Transaction Date(DD/MM/YYYY)): 16/11/2026 Booking Amount: Rs. 41,873.89 Rate of Interest: "
                "17.00 % p.a. Tenure: 06 months Processing Fee (Applicable Taxes): Rs. 45.00 EMI Amount: "
                "Rs. 7,408.17 First EMI Date(DD/MM/YYYY): 01/12/2026 We've enclosed your amortization schedule.")
        r = ex(text, subject="Details of Merchant EMI booked on your SBI Credit Card",
               name="SBI Card", addr="noreply@sbicard.com")
        self.assertEqual(r.kind, "booking")
        self.assertEqual((r.principal, r.rate, r.tenure, r.emi), (41873.89, 17.0, 6, 7408.17))
        self.assertEqual(r.first_emi, "2026-12-01")
        self.assertEqual(r.lender, "SBI Card")

    def test_purchase_converted_to_emi_ignores_refund_rule_amount(self):
        text = ("As per your request, we have converted the purchase made on your Credit Card 6528XXXXXXXX5003 "
                "for Rs 17,280.50 on June 16, 2026 into Equated Monthly Instalments (EMIs). Cancellation of "
                "Merchant EMI bookings is allowed if the difference is less than ₹1500.")
        r = ex(text, name="ICICI Bank", addr="credit_cards@icici.bank.in")
        self.assertEqual((r.kind, r.principal, r.card_ref), ("booking", 17280.5, "5003"))
        self.assertIsNone(r.emi)

    def test_personal_loan_on_card_ignores_savings_account(self):
        text = ("Thank you for choosing our Personal Loan on Credit Cards (PLCC) Facility. As per your request, "
                "we will credit Rs 170000 to your SBI Savings Account number ending with XX4069 towards the "
                "PLCC Facility availed on your ICICI Bank Credit Card ending with XX7001. Unsubscribe")
        r = ex(text, name="ICICI Bank", addr="credit_cards@icici.bank.in")
        self.assertEqual((r.kind, r.principal, r.card_ref, r.loan_ref), ("booking", 170000, "7001", ""))

    def test_cred_cash_withdrawal_with_unsubscribe_footer(self):
        text = ("CRED cash has you covered your withdrawal of ₹800000.0 from your CRED cash balance has been "
                "successfully credited to your bank account ending with XXXX4069 we have attached the lenders "
                "loan agreement. Unsubscribe")
        r = ex(text, name="", addr="welcome@newtap.in")
        self.assertEqual((r.kind, r.principal), ("booking", 800000))
        self.assertEqual(r.lender, "CRED cash (Newtap/L&T)")

    def test_easyemi_schedule_card_number_from_subject(self):
        r = ex("Your EasyEMI loan has been approved. Your EMI Repayment schedule is attached.",
               subject="EASYEMI AMORTIZATION SCHEDULE 652926XXXXXX5447 0000000000148774574",
               addr="termloans.creditcard@hdfcbank.bank.in")
        self.assertEqual((r.kind, r.card_ref), ("booking", "5447"))

    def test_monthly_rate_is_annualised(self):
        r = ex("Thank you for booking. Loan amount Rs 1,20,000 at 1.5% p.m. for 12 months")
        self.assertEqual((r.rate, r.tenure), (18.0, 12))


class NotLoans(unittest.TestCase):
    def test_promo_is_ignored(self):
        r = ex("You are pre-approved for a personal loan up to Rs 5,00,000 at EMI of Rs 999. Apply now!",
               addr="offers@somelender.com", name="")
        self.assertEqual(r.kind, "promo")
        self.assertIsNone(r.emi)

    def test_loan_on_card_offer(self):
        r = ex("Get a Loan on Credit Card! Rs. 120000 available at 1.76% p.m. Offer Valid Till 03rd Dec. "
               "Check EMI Plans >>", subject="Credit Card xx5447: New Loan Benefit Available")
        self.assertEqual(r.kind, "promo")

    def test_sip_is_investment(self):
        r = ex("Your next SIP instalment will be deducted in 2 days. SCHEME NAME Index Fund SIP AMOUNT ₹3,000.00 "
               "BANK ACCOUNT NO. 00000037834644069", name="Groww", addr="noreply@groww.in")
        self.assertEqual(r.kind, "investment")
        self.assertEqual(r.loan_ref, "")

    def test_portfolio_is_not_investment_mail(self):
        r = ex("Build your developer portfolio with these tips", addr="do-not-reply@hello.stackoverflow.email")
        self.assertNotEqual(r.kind, "investment")

    def test_card_terms_update_fee_is_not_emi(self):
        r = ex("Revision of EMI processing fees. The Post-Purchase EMI Processing Fee has been revised to ₹399 + GST.",
               subject="Important updates to your card", addr="info@federalbank.co.in")
        self.assertIsNone(r.emi)
        self.assertEqual(r.kind, "other")

    def test_new_credit_card_approval_is_not_a_loan(self):
        r = ex("your YES BANK Credit Card with ARN 2602091717223 has been approved and will reach you shortly.",
               addr="noreply@yes.bank.in")
        self.assertEqual(r.kind, "other")

    def test_credit_card_amount_due_not_emi(self):
        r = ex("Your credit card statement: total amount due Rs 15,000, minimum due Rs 750.",
               name="ICICI Bank", addr="cards@icicibank.com")
        self.assertIsNone(r.emi)


class Helpers(unittest.TestCase):
    def test_indian_grouping(self):
        from exp_finder.cli import rupees
        self.assertEqual(rupees(310000), "₹3,10,000")
        self.assertEqual(rupees(12345678), "₹1,23,45,678")
        self.assertEqual(rupees(999), "₹999")
        self.assertEqual(rupees(None), "—")

    def test_parsers(self):
        self.assertEqual(parse_amount("1,23,456.50"), 123456.5)
        self.assertIsNone(parse_amount("50"))
        self.assertEqual(find_loan_ref("loan no: 12"), "")
        self.assertEqual(parse_loose_date("01/12/2026"), "2026-12-01")
        self.assertEqual(parse_loose_date("05-Jan-27"), "2027-01-05")
        self.assertEqual(parse_loose_date("31/02/2026"), "")


if __name__ == "__main__":
    unittest.main()
