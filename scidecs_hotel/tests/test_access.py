# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import HotelCommon


@tagged("post_install", "-at_install")
class TestAccess(HotelCommon):

    def test_front_desk_whole_stay(self):
        """A receptionist without any accounting right does a complete stay."""
        self.assertFalse(self.desk.has_group("account.group_account_invoice"))
        booking = self.book(0, 2, self.r101, user=self.desk)
        folio = booking._get_folio().with_user(self.desk)
        self.env["hotel.payment"].with_user(self.desk).create({
            "folio_id": folio.id, "amount": 500, "journal_id": self.cash.id}).action_confirm()
        booking.action_check_in()
        self.env["hotel.folio.line"].with_user(self.desk).create({
            "folio_id": folio.id, "name": "Laundry", "price_unit": 100, "tax_ids": [(6, 0, self.tax18.ids)]})
        with self.at(2):
            booking.action_check_out()
            self.env["hotel.checkout"].with_user(self.desk).create({
                "reservation_id": booking.id, "journal_id": self.cash.id}).action_check_out()
        self.assertEqual((booking.state, folio.state, folio.balance), ("checked_out", "invoiced", 0))
        self.assertEqual(folio.invoice_id.amount_total, 2100 + 118)
        self.assertEqual(len(folio.payment_ids), 2)
        # The invoice of a folio can be read and printed, other invoices can't be seen.
        html = self.env["ir.actions.report"].with_user(self.desk)._render_qweb_html("account.report_invoice", folio.invoice_id.ids)[0]
        self.assertIn(folio.invoice_id.name.encode(), html)
        other = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": self.partner_a.id, "company_id": self.company.id,
            "invoice_line_ids": [(0, 0, {"name": "Secret", "price_unit": 5, "tax_ids": False})]})
        self.assertNotIn(other, self.env["account.move"].with_user(self.desk).search([]))
        with self.assertRaises(AccessError), mute_logger("odoo.addons.base.models.ir_rule", "odoo.addons.base.models.ir_access"):
            other.with_user(self.desk).read(["name"])
        with self.assertRaises(AccessError), mute_logger("odoo.addons.base.models.ir_model", "odoo.addons.base.models.ir_access"):
            folio.invoice_id.with_user(self.desk).write({"ref": "x"})

    def _other_accounting(self):
        """Records that have nothing to do with the hotel."""
        bill = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": self.partner_a.id, "company_id": self.company.id,
            "invoice_line_ids": [(0, 0, {"name": "Linen", "price_unit": 5, "tax_ids": False})]})
        payment = self.env["account.payment"].create({
            "payment_type": "outbound", "partner_type": "supplier", "partner_id": self.partner_a.id, "amount": 5,
            "journal_id": self.company_data["default_journal_bank"].id})
        return [payment, bill, *bill.line_ids]

    def _other_journals(self):
        journals = self.env["account.journal"].search([
            ("company_id", "=", self.company.id), ("type", "in", ("purchase", "general"))])
        self.assertEqual(set(journals.mapped("type")), {"purchase", "general"})
        return journals

    def test_accountant_with_front_desk_role(self):
        """The front desk role takes nothing away from someone who also does the accounts."""
        records = [*self._other_journals(), *self._other_accounting()]
        for role in ("account.group_account_invoice", "account.group_account_readonly"):
            user = self._user("hotel_" + role.split("_")[-1], "scidecs_hotel.group_hotel_frontdesk," + role)
            for record in records:
                with self.subTest(role=role, record=record):
                    self.assertIn(record, self.env[record._name].with_user(user).search([("id", "=", record.id)]))
                    record.with_user(user).read(["display_name"])

    def test_front_desk_sees_no_other_accounting(self):
        for record in self._other_accounting():
            with self.subTest(record=record):
                self.assertFalse(self.env[record._name].with_user(self.desk).search([("id", "=", record.id)]))
                with self.assertRaises(AccessError), mute_logger("odoo.addons.base.models.ir_rule", "odoo.addons.base.models.ir_access"):
                    record.with_user(self.desk).read(["display_name"])

    def test_front_desk_journals(self):
        """Purchase and sales staff need every journal, so the front desk role doesn't hide any.
        What a receptionist can pick as "Paid By" is limited in the wizards."""
        journals = self._other_journals()
        self.assertEqual(self.env["account.journal"].with_user(self.desk).search([("id", "in", journals.ids)]), journals)
        journals.with_user(self.desk).read(["display_name", "type"])
        booking = self.book(0, 2, self.r101, user=self.desk)
        booking.action_check_in()
        wizards = [
            self.env["hotel.payment"].with_user(self.desk).new({"folio_id": booking._get_folio().id}),
            self.env["hotel.checkout"].with_user(self.desk).new({"reservation_id": booking.id})]
        for wizard in wizards:
            offered = wizard.journal_ids
            self.assertIn(self.cash.id, offered.ids)
            self.assertLessEqual(set(offered.mapped("type")), {"cash", "bank", "credit"})
            self.assertEqual(offered.company_id, self.company)
        for journal in journals:
            with self.assertRaises(UserError):
                booking._get_folio().with_user(self.desk)._register_payment(100, journal.sudo())

    def test_front_desk_limits(self):
        booking = self.book(0, 2, self.r101, user=self.desk)
        booking.action_check_in()
        booking._post_due_nights()
        folio = booking.folio_ids
        Line = self.env["hotel.folio.line"].with_user(self.desk)
        with self.assertRaises(AccessError):
            Line.create({"folio_id": folio.id, "name": "Discount", "price_unit": -100})
        with self.assertRaises(AccessError):
            folio.line_ids.with_user(self.desk).unlink()
        with self.assertRaises(AccessError):
            folio.line_ids.with_user(self.desk).write({"tax_ids": False})
        extra = Line.create({"folio_id": folio.id, "name": "Tea", "price_unit": 10, "tax_ids": False, "kind": "room"})
        self.assertEqual(extra.kind, "extra")
        with self.assertRaises(AccessError):
            extra.price_unit = -10
        extra.unlink()
        with self.assertRaises(AccessError):
            folio.with_user(self.desk).write({"state": "closed"})
        with self.assertRaises(AccessError):
            self.r101.with_user(self.desk).write({"name": "999"})
        with self.assertRaises(AccessError):
            self.std.with_user(self.desk).write({"price": 1})
        with self.assertRaises(AccessError):
            booking.night_ids.with_user(self.desk).write({"price": 1})
        self.env["hotel.folio.line"].with_user(self.boss).create(
            {"folio_id": folio.id, "name": "Discount", "price_unit": -100, "tax_ids": False})

    def test_price_and_guest_rules(self):
        self.prop.price_manager_only = True
        with self.assertRaises(AccessError):
            self.book(3, 4, self.r101, user=self.desk, manual_price=True, nightly_price=1)
        booking = self.book(3, 4, self.r101, user=self.desk)
        with self.assertRaises(AccessError):
            booking.write({"manual_price": True, "nightly_price": 1})
        self.book(5, 6, self.r101, user=self.boss, manual_price=True, nightly_price=1)
        self.guest.do_not_rent = True
        with self.assertRaises(UserError):
            self.book(7, 8, self.r101, user=self.desk)
        self.book(7, 8, self.r101, user=self.boss)

    def test_housekeeping_sees_no_guests(self):
        self.book(0, 1, self.r101).action_check_in()
        room = self.r101.with_user(self.keeper)
        self.assertEqual(room.occupancy, "occupied")
        room.action_hk_next()
        room.write({"hk_note": "Towels"})
        with self.assertRaises(AccessError):
            room.write({"floor_id": False})
        for model in ("hotel.guest", "hotel.reservation", "hotel.folio", "hotel.folio.line", "hotel.night", "hotel.rate.plan", "hotel.day.close"):
            with self.assertRaises(AccessError, msg=model), mute_logger("odoo.addons.base.models.ir_model", "odoo.addons.base.models.ir_access"):
                self.env[model].with_user(self.keeper).search([])
        with self.assertRaises(AccessError):
            self.env["hotel.board"].with_user(self.keeper).get_data()

    def test_no_group_no_access(self):
        nobody = new_test_user(self.env, login="hotel_nobody", groups="base.group_user", company_id=self.company.id,
                               company_ids=[(6, 0, self.company.ids)])
        for model in ("hotel.room", "hotel.guest", "hotel.reservation", "hotel.property"):
            with self.assertRaises(AccessError, msg=model), mute_logger("odoo.addons.base.models.ir_model", "odoo.addons.base.models.ir_access"):
                self.env[model].with_user(nobody).search([])

    def test_id_number_is_restricted(self):
        self.guest.write({"id_type": "passport", "id_number": "AB1234567"})
        views = self.env["hotel.guest"].with_user(self.desk).get_views([(False, "list"), (False, "form")])
        arch = next(view["arch"] for kind, view in views["views"].items() if kind != "form")  # "tree" on Odoo 17
        self.assertNotIn('name="id_number"', arch)
        self.assertIn('name="id_number_masked"', arch)
        card = self.env["ir.actions.report"].with_user(self.desk)._render_qweb_html(
            "scidecs_hotel.registration_card", self.book(0, 1, self.r101).ids)[0].decode()
        self.assertNotIn("AB1234567", card)
        self.assertIn("4567", card)

    def test_companies_are_separate(self):
        other = self.env["res.company"].create({"name": "Other Inn"})
        their_type = self.env["hotel.room.type"].create({"name": "Std", "price": 1, "company_id": other.id, "tax_ids": False})
        their_room = self.env["hotel.room"].create({"name": "101", "room_type_id": their_type.id, "company_id": other.id})
        their_guest = self.env["hotel.guest"].create({"name": "Private Person", "company_id": other.id})
        self.env["hotel.reservation"].create({
            "guest_id": their_guest.id, "company_id": other.id, "room_type_id": their_type.id, "room_id": their_room.id,
            "checkin_date": self.today, "checkout_date": self.day(1)})
        for model, record in (("hotel.room", their_room), ("hotel.guest", their_guest), ("hotel.room.type", their_type)):
            self.assertNotIn(record, self.env[model].with_user(self.boss).search([]))
        self.assertFalse(self.env["hotel.night"].with_user(self.boss).search([("company_id", "=", other.id)]))
        self.assertNotIn(their_guest.partner_id, self.env["res.partner"].with_user(self.boss).search([("name", "=", "Private Person")]))
        with self.assertRaises(UserError):
            self.book(3, 4, self.r101, guest_id=their_guest.id)
        with self.assertRaises(UserError), mute_logger("odoo.addons.base.models.ir_rule", "odoo.addons.base.models.ir_access"):
            self.book(3, 4, room_type=self.std, user=self.desk, room_id=their_room.id)
        self.assertNotEqual(self.env["hotel.property"]._get(other), self.prop)
