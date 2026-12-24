# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta
from unittest.mock import patch

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import new_test_user


class HotelCommon(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data["company"]
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.env.user.write({"company_ids": [(4, cls.company.id)], "company_id": cls.company.id})
        cls.prop = cls.env["hotel.property"]._get(cls.company)
        cls.today = cls.env["hotel.property"]._today(cls.company)
        cls.tax5 = cls.env["account.tax"].create({"name": "T5", "amount": 5, "type_tax_use": "sale", "company_id": cls.company.id})
        cls.tax18 = cls.env["account.tax"].create({"name": "T18", "amount": 18, "type_tax_use": "sale", "company_id": cls.company.id})
        cls.std = cls.env["hotel.room.type"].create({
            "name": "Std", "price": 1000, "extra_adult": 200, "extra_child": 100, "base_occupancy": 2, "max_occupancy": 4,
            "company_id": cls.company.id, "tax_ids": [(6, 0, cls.tax5.ids)]})
        cls.dlx = cls.env["hotel.room.type"].create({
            "name": "Dlx", "price": 2000, "company_id": cls.company.id, "tax_ids": [(6, 0, cls.tax18.ids)]})
        cls.r101, cls.r102, cls.r201 = cls.env["hotel.room"].create([
            {"name": n, "room_type_id": t.id, "company_id": cls.company.id}
            for n, t in (("101", cls.std), ("102", cls.std), ("201", cls.dlx))])
        cls.guest = cls.env["hotel.guest"].create({"name": "Test Guest", "phone": "+91 90000 12345", "company_id": cls.company.id})
        cls.desk = cls._user("hotel_desk", "scidecs_hotel.group_hotel_frontdesk")
        cls.keeper = cls._user("hotel_keeper", "scidecs_hotel.group_hotel_housekeeping")
        cls.boss = cls._user("hotel_boss", "scidecs_hotel.group_hotel_manager")
        cls.cash = cls.company_data["default_journal_cash"]

    @classmethod
    def _user(cls, login, group):
        return new_test_user(cls.env, login=login, groups=group, company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)])

    def day(self, offset):
        return self.today + timedelta(days=offset)

    def book(self, start=0, end=2, room=None, room_type=None, user=None, **vals):
        env = self.env(user=user) if user else self.env
        return env["hotel.reservation"].create(dict({
            "guest_id": self.guest.id, "company_id": self.company.id, "checkin_date": self.day(start), "checkout_date": self.day(end),
            "room_type_id": (room_type or (room.room_type_id if room else self.std)).id, "room_id": room.id if room else False}, **vals))

    def at(self, offset, hour=13):
        """Pretend it is another day at the hotel."""
        self.env.invalidate_all()
        now = datetime.combine(self.day(offset), time(hour))
        return patch.object(type(self.env["hotel.property"]), "_now", lambda prop: now)
