# -*- coding: utf-8 -*-
from odoo.tests import Form, tagged

from .common import HotelCommon


@tagged("post_install", "-at_install")
class TestScreens(HotelCommon):

    def test_reports_render(self):
        booking = self.book(0, 2, self.r101)
        booking.action_check_in()
        booking._post_due_nights()
        close = self.env["hotel.day.close"].create({"date": self.today, "company_id": self.company.id})
        close.action_run()
        report = self.env["hotel.occupancy"].create({})
        report.action_refresh()
        Report = self.env["ir.actions.report"].with_user(self.desk)
        for name, record, text in (
                ("registration_card", booking, "Test Guest"), ("folio_document", booking.folio_ids, "not a tax invoice"),
                ("day_close_document", close, "Slept in the hotel"), ("occupancy_document", report, "RevPAR")):
            self.assertIn(text, Report._render_qweb_html("scidecs_hotel." + name, record.ids)[0].decode())

    def test_quick_booking_form(self):
        self.book(0, 2, self.r101)
        env = self.env(user=self.desk)
        with Form(env["hotel.quick.booking"]) as form:
            form.room_type_id = self.std
            self.assertEqual(form.room_id, self.r102)
            form.nights = 3
            self.assertEqual(form.checkout_date, self.day(3))
            form.checkout_date = self.day(5)
            self.assertEqual(form.nights, 5)
            form.guest_phone = "9000012345"
            self.assertEqual(form.guest_id, self.guest)
        form.record.action_book()

    def test_booking_and_folio_forms(self):
        env = self.env(user=self.desk)
        with Form(env["hotel.reservation"]) as form:
            form.guest_id = self.guest
            form.room_type_id = self.std
            form.checkin_date = self.day(4)
            self.assertEqual(form.checkout_date, self.day(5))
            form.checkout_date = self.day(6)
            self.assertIn("2 \u00d7", form.price_summary)
            form.room_id = self.r101
        booking = form.record
        self.assertEqual(booking.amount_room, 2000)
        extra = self.env["product.product"].create({
            "name": "Taxi", "type": "service", "list_price": 300, "hotel_extra": True, "taxes_id": [(6, 0, self.tax18.ids)]})
        with Form(booking._get_folio().with_env(env)) as form:
            with form.line_ids.new() as line:
                line.product_id = extra
                self.assertEqual(line.price_unit, 300)
        self.assertEqual(booking.folio_ids.amount_total, 354)

    def test_all_views_load(self):
        for user, models in ((self.desk, ("hotel.reservation", "hotel.guest", "hotel.group", "hotel.folio", "hotel.day.close", "hotel.room.block")),
                             (self.boss, ("hotel.room", "hotel.room.type", "hotel.rate.plan", "hotel.property")),
                             (self.keeper, ("hotel.room",))):
            for model in models:
                self.env[model].with_user(user).get_views([(False, "list"), (False, "form"), (False, "search")])
        for name in ("day_close_today", "occupancy", "arrivals", "departures", "in_house"):
            action = self.env.ref("scidecs_hotel.action_hotel_" + name).with_user(self.desk).run()
            self.assertTrue(action["res_model"])
        self.assertEqual(self.env.ref("scidecs_hotel.action_hotel_property").with_user(self.boss).run()["res_model"], "hotel.property")

    def test_day_close_title(self):
        close = self.env["hotel.day.close"].create({"date": "2026-12-24", "company_id": self.company.id})
        self.assertEqual(close.with_context(lang="en_US").display_name, "Night of 24 Dec 2026")
