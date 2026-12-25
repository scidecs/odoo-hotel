# -*- coding: utf-8 -*-
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from ..models import compat
from .common import HotelCommon


@tagged("post_install", "-at_install")
class TestFolio(HotelCommon):

    def stay(self, nights=2, room=None, **vals):
        booking = self.book(0, nights, room or self.r101, **vals)
        booking.action_check_in()
        return booking

    def close(self, offset):
        close = self.env["hotel.day.close"].create({"date": self.day(offset), "company_id": self.company.id})
        close.action_run()
        return close

    def extra(self, folio, price, taxes=None, quantity=1.0):
        return self.env["hotel.folio.line"].create({
            "folio_id": folio.id, "name": "Extra", "price_unit": price, "quantity": quantity,
            "tax_ids": [(6, 0, (taxes or self.tax18).ids)]})

    def test_end_of_day_never_charges_twice(self):
        booking = self.stay(3)
        close = self.close(0)
        self.assertEqual(close.charges_posted, 1)
        self.assertEqual(self.r101.hk_state, "dirty")
        self.r101.hk_state = "clean"
        close.action_run()
        close.action_run()
        self.assertEqual(close.charges_posted, 1)
        self.assertEqual(self.r101.hk_state, "clean", "A second run doesn't undo the cleaning")
        self.assertEqual(len(booking.folio_ids.line_ids), 1)
        with self.at(2):
            # One evening was forgotten: it is charged with its own date.
            self.close(2)
            self.assertEqual(booking.folio_ids.line_ids.sorted("date").mapped("date"), [self.day(0), self.day(1), self.day(2)])
        with self.at(3):
            booking._check_out()
        self.assertEqual(len(booking.folio_ids.line_ids), 3)
        self.assertEqual(booking.folio_ids.amount_untaxed, 3000)

    def test_end_of_day_figures(self):
        self.stay(2)
        self.stay(2, self.r201)
        self.env["hotel.room.block"].create({"room_id": self.r102.id, "reason": "x", "date_from": self.today, "date_to": self.today})
        close = self.close(0)
        self.assertEqual((close.rooms_total, close.rooms_blocked, close.rooms_sold), (3, 1, 2))
        self.assertEqual((close.occupancy, close.revenue, close.adr, close.revpar), (100.0, 3000.0, 1500.0, 1500.0))
        report = self.env["hotel.occupancy"].create({"date_from": self.today, "date_to": self.day(1)})
        report.action_refresh()
        self.assertEqual((report.rooms_available, report.rooms_sold), (5, 4))
        self.assertEqual((report.revenue, report.adr, report.revpar, report.occupancy), (6000, 1500, 1200, 80))

    def test_end_of_day_rules(self):
        with self.assertRaises(UserError):
            self.close(1)
        booking = self.book(0, 1, self.r101)
        close = self.env["hotel.day.close"].create({"date": self.today, "company_id": self.company.id, "mark_no_show": True})
        self.assertEqual(close.pending_arrival_ids, booking)
        close.action_run()
        self.assertEqual(booking.state, "no_show")
        self.assertEqual(close.no_shows, 1)
        with self.assertRaises(UserError):
            close.unlink()

    def test_automatic_end_of_day(self):
        booking = self.stay(3)
        with self.at(1):
            self.env["hotel.property"]._cron_daily()
            self.assertFalse(booking.folio_ids.line_ids, "Off by default")
        self.prop.auto_close = True
        with self.at(1, hour=3):
            self.env["hotel.property"]._cron_daily()
            self.assertFalse(booking.folio_ids.line_ids, "Not before four in the morning")
        with self.at(1):
            self.env["hotel.property"]._cron_daily()
            self.env["hotel.property"]._cron_daily()
        self.assertEqual(booking.folio_ids.line_ids.mapped("date"), [self.today])

    def _check_same(self, folio):
        folio.action_create_invoice()
        move = folio.invoice_id
        self.assertEqual(move.state, "posted")
        for ours, theirs in (("amount_untaxed", "amount_untaxed"), ("amount_tax", "amount_tax"), ("amount_total", "amount_total")):
            self.assertAlmostEqual(folio[ours], move[theirs], places=2)
        return move

    def test_invoice_matches_folio_to_the_paisa(self):
        for method in ("round_per_line", "round_globally"):
            self.company.tax_calculation_rounding_method = method
            for included in (False, True):
                if compat.ODOO_MAJOR >= 20:
                    self.company.account_price_include = "tax_included" if included else "tax_excluded"
                a, b, c = self.env["account.tax"].create([{
                    "name": "%s %s %s" % (rate, method, included), "amount": rate, "type_tax_use": "sale", "company_id": self.company.id,
                    **({"price_include_override": "tax_included" if included else "tax_excluded"} if compat.ODOO_MAJOR >= 18
                       else {"price_include": included})} for rate in (2.5, 2.52, 18)])
                self.std.tax_ids = a | b
                booking = self.stay(3, manual_price=True, nightly_price=1333.33)
                folio = booking._get_folio()
                for price, quantity in ((33.33, 3), (0.07, 1), (99.99, 1.5), (10.01, 7)):
                    self.extra(folio, price, c, quantity)
                with self.at(3):
                    booking._check_out()
                    self._check_same(folio)
                booking.night_ids.sudo().write({"released": True})

    def test_folio_keeps_tax_mode(self):
        """Odoo 20 decides per company whether prices include tax; an open folio keeps what it started with."""
        booking = self.stay(1)
        folio = booking._get_folio()
        booking._post_due_nights()
        total = folio.amount_total
        if compat.ODOO_MAJOR >= 20:
            self.company.account_price_include = "tax_included"
        self.extra(folio, 100, self.tax5)
        self.assertAlmostEqual(folio.amount_total, total + 105)
        self._check_same(folio)

    def test_deposit_payment_and_invoice(self):
        booking = self.book(0, 2, self.r101)
        folio = booking._get_folio()
        folio._register_payment(500, self.cash)
        self.assertEqual(booking.balance, -500)
        booking.action_check_in()
        self.assertEqual(booking._get_folio(), folio, "The deposit stays on the folio of the stay")
        with self.at(2):
            booking.action_check_out()
            wizard = self.env["hotel.checkout"].create({"reservation_id": booking.id, "journal_id": self.cash.id})
            self.assertEqual(wizard.balance, 1600)
            wizard.action_check_out()
        self.assertEqual(folio.state, "invoiced")
        self.assertEqual(folio.amount_paid, 2100)
        self.assertEqual(folio.balance, 0)
        self.assertEqual(folio.invoice_id.amount_residual, 0)
        self.assertIn(folio.invoice_id.payment_state, ("paid", "in_payment"))

    def test_deposit_larger_than_bill_is_refunded(self):
        booking = self.book(0, 1, self.r101)
        booking._get_folio()._register_payment(3000, self.cash)
        booking.action_check_in()
        with self.at(1):
            self.env["hotel.checkout"].create({"reservation_id": booking.id, "journal_id": self.cash.id}).action_check_out()
        folio = booking.folio_ids
        self.assertEqual(folio.amount_paid, 1050)
        self.assertEqual(folio.balance, 0)
        self.assertEqual(folio.invoice_id.amount_residual, 0)

    def test_leave_balance_open_and_late_payment(self):
        booking = self.stay(1)
        with self.at(1):
            self.env["hotel.checkout"].create({"reservation_id": booking.id, "leave_open": True}).action_check_out()
        folio = booking.folio_ids
        self.assertEqual(folio.balance, 1050)
        # Paid in accounting on the invoice itself: the folio sees it.
        self.env["account.payment.register"].with_context(active_model="account.move", active_ids=folio.invoice_id.ids).create(
            {"amount": 50, "journal_id": self.cash.id}).action_create_payments()
        self.assertEqual(folio.balance, 1000)
        folio._register_payment(1000, self.cash)
        self.assertEqual(folio.balance, 0)
        self.assertEqual(folio.invoice_id.amount_residual, 0)

    def test_payment_rules(self):
        folio = self.stay(1)._get_folio()
        with self.assertRaises(UserError):
            folio._register_payment(0, self.cash)
        with self.assertRaises(UserError):
            folio._register_payment(100, self.company_data["default_journal_sale"])
        with self.assertRaises(UserError):
            folio._register_payment(100, self.cash, "refund")
        folio._register_payment(100, self.cash)
        with self.assertRaises(UserError):
            folio.partner_id = self.partner_a

    def test_split(self):
        booking = self.stay(1)
        booking._post_due_nights()
        folio = booking.folio_ids
        self.extra(folio, 100.01)
        before = folio.amount_untaxed
        wizard = self.env["hotel.folio.move"].with_context(default_folio_id=folio.id).create({
            "percent": 33.33, "target": "new", "partner_id": self.partner_a.id})
        self.assertEqual(len(wizard.line_ids), 2)
        other = self.env["hotel.folio"].browse(wizard.action_move()["res_id"])
        self.assertAlmostEqual(folio.amount_untaxed + other.amount_untaxed, before, places=2)
        self.assertEqual(other.partner_id, self.partner_a)
        booking._post_due_nights()
        self.assertEqual(len(folio.line_ids), 2, "A split night isn't charged again")
        self.env["hotel.folio.move"].with_context(default_folio_id=other.id).create({
            "target": "existing", "target_folio_id": folio.id}).action_move()
        self.assertFalse(other.line_ids)
        self.assertAlmostEqual(folio.amount_untaxed, before, places=2)
        other.action_close()
        self._check_same(folio)

    def test_closed_folio_is_locked(self):
        booking = self.stay(2)
        booking._post_due_nights()
        folio = booking.folio_ids
        line = folio.line_ids
        folio.action_create_invoice()
        with self.assertRaises(UserError):
            self.extra(folio, 10)
        with self.assertRaises(UserError):
            line.write({"price_unit": 1})
        with self.assertRaises(UserError):
            line.unlink()
        with self.assertRaises(UserError):
            folio.action_create_invoice()
        with self.assertRaises(UserError):
            folio.action_reopen()
        # The second night goes to a new folio, not to the invoiced one.
        with self.at(2):
            booking._check_out()
        self.assertEqual(len(booking.folio_ids), 2)
        invoice = folio.invoice_id
        invoice.button_draft()
        invoice.button_cancel()
        folio.action_reopen()
        self.extra(folio, 10)
        self._check_same(folio)
        self.assertNotEqual(folio.invoice_id, invoice)

    def test_correct_a_charged_night(self):
        booking = self.stay(2)
        booking._post_due_nights()
        night = booking.night_ids.sorted("date")[0]
        with self.assertRaises(UserError):
            night.with_user(self.boss).price = 500
        with self.assertRaises(UserError):
            booking.checkin_date = self.day(1)
        booking.folio_ids.line_ids.with_user(self.boss).unlink()
        self.assertFalse(night.posted)
        night.with_user(self.boss).price = 500
        booking._post_due_nights()
        self.assertEqual(booking.folio_ids.amount_untaxed, 500)

    def test_tax_bands(self):
        Band = self.env["hotel.tax.band"]
        base = {"company_id": self.company.id}
        Band.create(dict(base, price_from=0, price_to=1500, tax_ids=[(6, 0, self.tax5.ids)]))
        Band.create(dict(base, price_from=1500.01, price_to=0, tax_ids=[(6, 0, self.tax18.ids)]))
        with self.assertRaises(ValidationError):
            Band.create(dict(base, price_from=1000, price_to=1200))
        booking = self.stay(2, manual_price=True, nightly_price=1500)
        booking.night_ids.sorted("date")[1].with_user(self.boss).price = 1600
        with self.at(2):
            booking._check_out()
        self.assertEqual(booking.folio_ids.line_ids.sorted("date").mapped("tax_ids"), self.tax5 | self.tax18)
        self.assertEqual(booking.folio_ids.amount_tax, 75 + 288)

    def test_id_retention(self):
        self.guest.write({"id_type": "passport", "id_number": "AB1234567"})
        self.assertEqual(self.guest.id_number_masked, "\u2022\u2022\u2022\u20224567")
        booking = self.stay(1)
        with self.at(1):
            booking._check_out()
        with self.at(40):
            self.env["hotel.property"]._cron_daily()
            self.assertTrue(self.guest.id_number, "Kept until someone sets a period")
            self.prop.id_retention_days = 60
            self.env["hotel.property"]._cron_daily()
            self.assertTrue(self.guest.id_number)
            self.prop.id_retention_days = 30
            waiting = self.book(41, 42, self.r101)
            self.env["hotel.property"]._cron_daily()
            self.assertTrue(self.guest.id_number, "Kept while a booking is open")
            waiting.action_cancel()
            self.env["hotel.property"]._cron_daily()
        self.assertFalse(self.guest.id_number)

    def test_usage_counts_only(self):
        self.stay(1)
        stats = self.env["hotel.usage"]._stats()
        self.assertGreaterEqual(stats["bookings"]["checked_in"], 1)
        flat = [v for value in stats.values() for v in (value.values() if isinstance(value, dict) else [value])]
        self.assertTrue(all(isinstance(v, int) for v in flat))
