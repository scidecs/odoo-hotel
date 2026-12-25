# -*- coding: utf-8 -*-
from odoo import _
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from . import compat

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class HotelRatePlan(models.Model):
    _name = "hotel.rate.plan"
    _description = "Rate Plan"
    _order = "sequence, name"
    _check_company_auto = True

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    description = fields.Char(string="What Is Included", help="For example: room with breakfast.")
    rule_ids = fields.One2many("hotel.rate.rule", "plan_id", string="Prices", copy=True)
    company_id = fields.Many2one("res.company", string="Property", required=True, index=True,
                                 default=lambda self: self.env.company)

    compat.sql_constraints(locals(), (
        "name_company_uniq", "unique(name, company_id)", "This property already has a rate plan with this name."))

    def _night_price(self, room_type, day, adults, children):
        """Price of one night: the first matching line of the plan, else the price of the room type.

        Extra guests are those above the guests included in the room type; adults fill the included places first.
        """
        rule = self.sudo().rule_ids.filtered(lambda r: r._matches(room_type, day))[:1]
        price = rule.price if rule else room_type.price
        extra = rule if rule.own_extra else room_type
        included = room_type.base_occupancy
        extra_adults = max(0, adults - included)
        extra_children = max(0, children - max(0, included - adults))
        return room_type.company_id.currency_id.round(
            price + extra_adults * extra.extra_adult + extra_children * extra.extra_child)


class HotelRateRule(models.Model):
    _name = "hotel.rate.rule"
    _description = "Rate Plan Price"
    _order = "sequence, id"
    _check_company_auto = True

    plan_id = fields.Many2one("hotel.rate.plan", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Season or Occasion")
    room_type_id = fields.Many2one("hotel.room.type", string="Room Type", ondelete="cascade", check_company=True,
                                   help="Empty applies to every room type.")
    date_from = fields.Date(string="From Night")
    date_to = fields.Date(string="To Night")
    mon = fields.Boolean(string="Mon", default=True)
    tue = fields.Boolean(string="Tue", default=True)
    wed = fields.Boolean(string="Wed", default=True)
    thu = fields.Boolean(string="Thu", default=True)
    fri = fields.Boolean(string="Fri", default=True)
    sat = fields.Boolean(string="Sat", default=True)
    sun = fields.Boolean(string="Sun", default=True)
    price = fields.Monetary(string="Nightly Price", required=True)
    own_extra = fields.Boolean(string="Own Extra Charges",
                               help="Use the extra adult and child prices on this line, not those of the room type.")
    extra_adult = fields.Monetary(string="Extra Adult")
    extra_child = fields.Monetary(string="Extra Child")
    company_id = fields.Many2one(related="plan_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")

    compat.sql_constraints(locals(), (
        "price_positive", "check(price >= 0 and extra_adult >= 0 and extra_child >= 0)", "Prices can't be negative."))

    @api.constrains("date_from", "date_to", *DAYS)
    def _check_dates(self):
        for rule in self:
            if rule.date_from and rule.date_to and rule.date_to < rule.date_from:
                raise ValidationError(_("A price can't end before it starts."))
            if not any(rule[day] for day in DAYS):
                raise ValidationError(_("Choose at least one weekday for each price."))

    def _matches(self, room_type, day):
        self.ensure_one()
        return ((not self.room_type_id or self.room_type_id == room_type)
                and (not self.date_from or self.date_from <= day)
                and (not self.date_to or day <= self.date_to)
                and self[DAYS[day.weekday()]])
