# -*- coding: utf-8 -*-
from datetime import date, timedelta

from psycopg2 import errors

from odoo import SUPERUSER_ID, api, sql_db
from odoo.exceptions import UserError, ValidationError
from odoo.modules.registry import Registry
from odoo.tests import BaseCase, get_db_name, tagged
from odoo.tools import mute_logger

from .common import HotelCommon


@tagged("post_install", "-at_install")
class TestBooking(HotelCommon):

    def test_no_double_booking_overlaps(self):
        self.book(5, 8, self.r101)
        for start, end in ((5, 8), (4, 6), (7, 10), (6, 7), (1, 20)):
            with self.assertRaises(ValidationError, msg="%s-%s" % (start, end)):
                self.book(start, end, self.r101)
        # Back to back is fine: the departure day is free for the next guest.
        self.book(8, 9, self.r101)
        self.book(3, 5, self.r101)

    def test_moving_dates_onto_another_booking(self):
        self.book(5, 8, self.r101)
        other = self.book(1, 3, self.r101)
        with self.assertRaises(ValidationError):
            other.checkout_date = self.day(6)
        with self.assertRaises(ValidationError):
            self.book(5, 6, self.r102).room_id = self.r101

    def test_database_refuses_double_booking(self):
        """The last line of defence, below all Python checks."""
        first = self.book(5, 6, self.r101)
        second = self.book(5, 6, self.r102)
        self.env.flush_all()
        with self.assertRaises(errors.UniqueViolation), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            self.env.cr.execute("UPDATE hotel_night SET room_id = %s WHERE reservation_id = %s", (self.r101.id, second.id))
        with self.assertRaises(ValidationError), mute_logger("odoo.sql_db"):
            self.env["hotel.night"].sudo()._guarded(lambda: second.sudo().night_ids.write({"room_id": self.r101.id}))
        self.assertEqual(first.night_ids.room_id, self.r101)

    def test_capacity_without_room_number(self):
        self.book(5, 7)
        self.book(6, 8)
        with self.assertRaises(ValidationError):
            self.book(6, 7)
        self.book(7, 8)
        self.assertEqual(self.env["hotel.night"].search_count([("room_id", "=", False), ("date", "=", self.day(6))]), 2)

    def test_cancel_frees_and_reinstate_checks(self):
        booking = self.book(5, 7, self.r101)
        booking.action_cancel()
        self.assertTrue(all(booking.night_ids.mapped("released")))
        other = self.book(5, 7, self.r101)
        with self.assertRaises(ValidationError):
            booking.action_reinstate()
        other.action_cancel()
        booking.invalidate_recordset()
        booking.action_reinstate()
        self.assertEqual(booking.state, "confirmed")
        self.assertFalse(any(booking.night_ids.mapped("released")))

    def test_out_of_order(self):
        block = self.env["hotel.room.block"].create({
            "room_id": self.r101.id, "reason": "Paint", "date_from": self.day(2), "date_to": self.day(3)})
        with self.assertRaises(ValidationError):
            self.book(3, 5, self.r101)
        self.book(4, 5, self.r101)
        self.book(2, 4)
        with self.assertRaises(ValidationError):
            self.book(2, 4)
        block.action_back_in_service()
        self.book(3, 4, self.r101)
        self.book(8, 9, self.r102)
        with self.assertRaises(ValidationError):
            self.env["hotel.room.block"].create({
                "room_id": self.r102.id, "reason": "x", "date_from": self.day(8), "date_to": self.day(8)})

    def test_bad_input(self):
        with self.assertRaises(ValidationError):
            self.book(3, 3, self.r101)
        with self.assertRaises(ValidationError):
            self.book(1, 2, self.r101, adults=0)
        with self.assertRaises(ValidationError):
            self.book(1, 2, self.r101, adults=5)
        with self.assertRaises(ValidationError):
            self.book(1, 2, self.r101, manual_price=True, nightly_price=-5)
        booking = self.book(1, 2, self.r101)
        with self.assertRaises(UserError):
            booking.write({"state": "checked_out"})
        with self.assertRaises(UserError):
            booking.unlink()
        with self.assertRaises(UserError):
            booking.action_check_in()
        with self.assertRaises(UserError):
            self.r101.write({"active": False})
        with self.assertRaises(UserError):
            self.r101.unlink()

    def test_rate_plan(self):
        plan = self.env["hotel.rate.plan"].create({"name": "P", "company_id": self.company.id, "rule_ids": [
            (0, 0, {"sequence": 1, "room_type_id": self.std.id, "date_from": "2030-12-24", "date_to": "2030-12-25", "price": 5000}),
            (0, 0, {"sequence": 2, "room_type_id": self.std.id, "price": 1500, "mon": False, "tue": False, "wed": False,
                    "thu": False, "sun": False, "own_extra": True, "extra_adult": 300}),
        ]})
        price = lambda d, adults=2, children=0: plan._night_price(self.std, d, adults, children)
        self.assertEqual(price(date(2030, 12, 24)), 5000)  # season before weekday
        self.assertEqual(price(date(2030, 12, 27)), 1500)  # Friday
        self.assertEqual(price(date(2030, 12, 29)), 1000)  # Sunday: price of the room type
        self.assertEqual(price(date(2030, 12, 29), 3), 1200)
        self.assertEqual(price(date(2030, 12, 27), 3), 1800)  # the line's own extra charge
        self.assertEqual(price(date(2030, 12, 29), 1, 1), 1000)  # the child takes the free place
        self.assertEqual(price(date(2030, 12, 29), 2, 2), 1200)
        booking = self.env["hotel.reservation"].create({
            "guest_id": self.guest.id, "company_id": self.company.id, "room_type_id": self.std.id, "rate_plan_id": plan.id,
            "checkin_date": "2030-12-25", "checkout_date": "2030-12-28"})
        self.assertEqual(booking.night_ids.sorted("date").mapped("price"), [5000, 1000, 1500])
        self.assertEqual(booking.amount_room, 7500)
        booking.adults = 3
        self.assertEqual(booking.amount_room, 7500 + 200 + 200 + 300)

    def test_manual_night_price_survives_date_change(self):
        booking = self.book(1, 3, self.r101)
        booking.night_ids.sorted("date")[0].with_user(self.boss).price = 777
        booking.checkout_date = self.day(4)
        self.assertEqual(booking.night_ids.sorted("date").mapped("price"), [777, 1000, 1000])

    def test_check_in_move_extend_leave_early(self):
        booking = self.book(0, 3, self.r101)
        booking.action_check_in()
        self.assertEqual(booking.state, "checked_in")
        self.assertEqual(self.r101.occupancy, "occupied")
        with self.at(1):
            self.env["hotel.stay.change"].create({
                "reservation_id": booking.id, "kind": "room", "new_room_id": self.r201.id}).action_apply()
            self.assertEqual(booking.room_id, self.r201)
            self.assertEqual(self.r101.hk_state, "dirty")
            nights = booking.night_ids.sorted("date")
            self.assertEqual(nights.room_id.mapped("name"), ["101", "201"])
            self.assertEqual(nights[0].room_id, self.r101, "The night already slept keeps its room")
            self.assertEqual(nights.mapped("price"), [1000] * 3, "A free upgrade keeps the price")
            self.book(1, 3, self.r101)
            self.env["hotel.stay.change"].create({
                "reservation_id": booking.id, "kind": "dates", "checkout_date": self.day(5)}).action_apply()
            self.assertEqual(booking.nights, 5)
        with self.at(2):
            booking._check_out()
            self.assertEqual(booking.state, "checked_out")
            self.assertEqual(booking.checkout_date, self.day(2))
            self.assertEqual(len(booking.night_ids), 2)
            self.assertEqual(self.r201.hk_state, "dirty")
            self.book(2, 5, self.r201)

    def test_move_with_new_price(self):
        booking = self.book(0, 3, self.r101)
        booking.action_check_in()
        with self.at(1):
            booking._post_due_nights()
            self.env["hotel.stay.change"].create({
                "reservation_id": booking.id, "kind": "room", "new_room_id": self.r201.id, "reprice": True}).action_apply()
        self.assertEqual(booking.night_ids.sorted("date").mapped("price"), [1000, 2000, 2000])

    def test_same_day_departure_charges_one_night(self):
        booking = self.book(0, 3, self.r101)
        booking.action_check_in()
        booking._check_out()
        self.assertEqual(booking.folio_ids.line_ids.mapped("price_unit"), [1000])
        again = self.book(0, 1, self.r101)
        again.action_check_in()

    def test_room_still_occupied(self):
        late = self.book(0, 1, self.r101)
        late.action_check_in()
        with self.at(1):
            after = self.book(1, 2, self.r101)
            with self.assertRaises(UserError):
                after.action_check_in()
            self.assertFalse(late.is_late, "Due out today is not overdue yet")
        with self.at(2):
            self.assertTrue(late.is_late)

    def test_check_in_rules(self):
        self.prop.write({"clean_only": True, "require_id": True})
        booking = self.book(0, 1, self.r101)
        with self.assertRaises(UserError):
            booking.action_check_in()
        self.guest.write({"id_type": "passport", "id_number": "X1234567"})
        self.r101.hk_state = "dirty"
        with self.assertRaises(UserError):
            booking.action_check_in()
        self.r101.action_mark_clean()
        booking.action_check_in()

    def test_room_chosen_at_check_in(self):
        booking = self.book(0, 2)
        self.r101.hk_state = "dirty"
        booking.action_check_in()
        self.assertEqual(booking.room_id, self.r102, "The clean room is taken first")

    def test_no_show(self):
        booking = self.book(0, 2, self.r101)
        booking.action_no_show()
        self.book(0, 2, self.r101)
        with self.assertRaises(UserError):
            self.book(3, 4, self.r102).action_no_show()

    def test_group(self):
        group = self.env["hotel.group"].create({
            "name": "G", "guest_id": self.guest.id, "company_id": self.company.id, "checkin_date": self.today, "checkout_date": self.day(2)})
        add = self.env["hotel.group.rooms"].create({"group_id": group.id, "room_type_id": self.std.id, "count": 3})
        self.assertEqual(add.free_count, 2)
        with self.assertRaises(UserError):
            add.action_add()
        add.count = 2
        add.action_add()
        self.assertEqual(group.reservation_ids.room_id, self.r101 | self.r102)
        group.action_check_in_all()
        with self.at(2):
            group.reservation_ids._check_out()
        self.assertEqual(len(group.folio_id.line_ids), 4)
        self.assertFalse(group.reservation_ids.folio_ids, "One bill for the group")
        group.folio_id.action_create_invoice()
        self.assertEqual(group.folio_id.invoice_id.amount_untaxed, 4000)

    def test_quick_booking(self):
        Quick = self.env["hotel.quick.booking"].with_user(self.desk)
        wizard = Quick.create({"checkin_date": self.today, "nights": 2, "room_type_id": self.std.id, "guest_name": "New Person",
                               "guest_phone": "98765 00000", "guest_id_type": "passport", "guest_id_number": "Z9998887"})
        self.assertEqual(wizard.checkout_date, self.day(2))
        self.assertEqual(wizard.room_id, self.r101)
        self.assertIn("2 \u00d7", wizard.price_summary)
        action = wizard.action_book_check_in()
        booking = self.env["hotel.reservation"].browse(action["res_id"])
        self.assertEqual(booking.state, "checked_in")
        self.assertEqual(booking.guest_id.id_number, "Z9998887")
        self.assertFalse(wizard.guest_id_number, "No copy of the ID number stays in the wizard")
        self.assertEqual(self.env["hotel.guest"]._find_by_phone("+91-9876500000", self.company), booking.guest_id)
        with self.assertRaises(UserError):
            Quick.create({"checkin_date": self.today, "room_type_id": self.std.id}).action_book()

    def test_room_setup_on_empty_property(self):
        company = self.env["res.company"].create({"name": "Second Inn"})
        env = self.env(context=dict(self.env.context, allowed_company_ids=[company.id]))
        self.env.user.company_ids += company
        data = env["hotel.board"].get_data()
        self.assertFalse(data["types"])
        self.assertEqual(data["stats"]["free"], 0)
        env["hotel.occupancy"].create({}).action_refresh()
        env["hotel.day.close"].create({"date": self.today}).action_run()
        setup = env["hotel.room.setup"].create({})
        self.assertEqual(len(setup.line_ids), 2)
        setup.action_create()
        rooms = env["hotel.room"].search([("company_id", "=", company.id)])
        self.assertEqual(rooms.mapped("name"), ["101", "102", "103", "104", "105", "201", "202", "203"])
        self.assertEqual(len(env["hotel.board"].get_data()["types"]), 2)

    def test_board(self):
        booking = self.book(0, 3, self.r101)
        self.book(1, 2)
        self.env["hotel.room.block"].create({"room_id": self.r102.id, "reason": "Fix", "date_from": self.day(3), "date_to": self.day(4)})
        data = self.env["hotel.board"].with_user(self.desk).get_data(str(self.today), 7)
        std = next(t for t in data["types"] if t["id"] == self.std.id)
        self.assertEqual(std["free"][:5], [1, 0, 1, 1, 1])
        bar = std["rooms"][0]["bars"][0]
        self.assertEqual((bar["reservation_id"], bar["start"], bar["span"]), (booking.id, 0, 3))
        self.assertEqual(std["rooms"][1]["bars"][0]["css"], "blocked")
        self.assertEqual(len(std["waiting"]), 1)
        self.assertEqual(data["stats"]["arrivals"], 1)
        later = self.env["hotel.board"].get_data(str(self.day(1)), 7)
        std = next(t for t in later["types"] if t["id"] == self.std.id)
        self.assertTrue(std["rooms"][0]["bars"][0]["cut"], "A stay that began earlier starts at the edge")


@tagged("post_install", "-at_install")
class TestSimultaneous(BaseCase):
    """Two real database connections booking at the same time. Data is committed, so it is removed at the end."""

    def setUp(self):
        super().setUp()
        self.registry = Registry(get_db_name())
        self.db = sql_db.db_connect(get_db_name())
        with self.db.cursor() as cr:
            env = self._env(cr)
            company = env["res.company"].search([], limit=1, order="id")
            today = env["hotel.property"]._today(company)
            rtype = env["hotel.room.type"].create({"name": "Race type", "price": 1, "company_id": company.id, "tax_ids": False})
            room = env["hotel.room"].create({"name": "RACE-1", "room_type_id": rtype.id, "company_id": company.id})
            guest = env["hotel.guest"].create({"name": "Race guest", "company_id": company.id})
            self.ids = {"hotel.room": room.id, "hotel.room.type": rtype.id, "hotel.guest": guest.id, "res.partner": guest.partner_id.id}
            self.vals = {"guest_id": guest.id, "company_id": company.id, "room_type_id": rtype.id,
                         "checkin_date": today + timedelta(days=30), "checkout_date": today + timedelta(days=32)}
        self.addCleanup(self._clean)

    def _env(self, cr):
        return api.Environment(cr, SUPERUSER_ID, {"tracking_disable": True})

    def _clean(self):
        with self.db.cursor() as cr:
            env = self._env(cr)
            bookings = env["hotel.reservation"].search([("room_type_id", "=", self.ids["hotel.room.type"])])
            bookings.action_cancel()
            bookings.unlink()
            for model in ("hotel.room", "hotel.room.type", "hotel.guest", "res.partner"):
                env[model].browse(self.ids[model]).unlink()

    def _race(self, vals):
        with self.db.cursor() as second:
            second.execute("SELECT count(*) FROM hotel_night")  # its view of the data starts here
            with self.db.cursor() as first:
                self._env(first)["hotel.reservation"].create(dict(vals))
            # The first booking is saved, but the second transaction can't see it: a plain check would let it pass.
            with self.assertRaises(errors.SerializationFailure), mute_logger("odoo.sql_db"):
                self._env(second)["hotel.reservation"].create(dict(vals))
            second.rollback()
            # Odoo repeats such a request by itself; now the clash is seen and explained.
            with self.assertRaises(ValidationError):
                self._env(second)["hotel.reservation"].create(dict(vals))
            second.rollback()
        with self.db.cursor() as cr:
            self.assertEqual(self._env(cr)["hotel.reservation"].search_count(
                [("room_type_id", "=", self.ids["hotel.room.type"])]), 1)

    def test_same_room(self):
        self._race(dict(self.vals, room_id=self.ids["hotel.room"]))

    def test_last_room_of_a_type(self):
        self._race(self.vals)
