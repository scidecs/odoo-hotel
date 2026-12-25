# -*- coding: utf-8 -*-
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.tools.convert import convert_file


@tagged("post_install", "-at_install")
class TestDemo(TransactionCase):
    """The demo hotel loads, also around midnight when the server and the hotel are on different days."""

    def _load(self, days=0):
        now = fields.Datetime.now() + timedelta(days=days)
        with patch.object(type(self.env["hotel.property"]), "_now", lambda prop: now):
            convert_file(self.env, "scidecs_hotel", "demo/hotel_demo.xml", {}, "init", noupdate=True)
            company = self.env.company
            rooms = self.env["hotel.board"].get_data(False, 14)["types"]
            self.assertTrue(rooms)
            self.assertEqual(self.env["hotel.reservation"].search_count(
                [("company_id", "=", company.id), ("state", "=", "checked_in")]), 6)
            folio = self.env.ref("scidecs_hotel.demo_booking_0")._get_folio()
            self.assertGreater(folio.amount_total, 0)

    def test_demo(self):
        self._load()

    def test_demo_hotel_already_tomorrow(self):
        self._load(1)

    def test_demo_hotel_still_yesterday(self):
        self._load(-1)

    def test_scheduled_actions_repeat(self):
        cron = self.env.ref("scidecs_hotel.cron_hotel_daily")
        if "numbercall" in cron._fields:
            self.assertEqual(cron.numbercall, -1)
            self.assertEqual(self.env.ref("scidecs_hotel.cron_scidecs_usage").numbercall, -1)
        self.assertTrue(cron.active)
