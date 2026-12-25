# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models import compat


class HotelOccupancy(models.TransientModel):
    _name = "hotel.occupancy"
    _description = "Occupancy Report"

    company_id = fields.Many2one("res.company", required=True, readonly=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(string="From Night", required=True,
                            default=lambda self: self.env["hotel.property"]._today() - timedelta(days=6))
    date_to = fields.Date(string="To Night", required=True, default=lambda self: self.env["hotel.property"]._today() + timedelta(days=7))
    room_type_id = fields.Many2one("hotel.room.type", string="Room Type", domain="[('company_id', '=', company_id)]")
    line_ids = fields.One2many("hotel.occupancy.line", "report_id", readonly=True)
    rooms_available = fields.Integer(string="Room Nights Available", readonly=True)
    rooms_sold = fields.Integer(string="Room Nights Sold", readonly=True)
    revenue = fields.Monetary(string="Room Revenue", readonly=True)
    occupancy = fields.Float(string="Occupancy %", readonly=True, digits=(5, 1))
    adr = fields.Monetary(string="ADR", readonly=True)
    revpar = fields.Monetary(string="RevPAR", readonly=True)

    @api.depends("date_from", "date_to")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = self.env._("Occupancy, ADR and RevPAR")

    @api.model
    def action_open(self):
        report = self.create({})
        return report.action_refresh()

    def action_refresh(self):
        self.ensure_one()
        compat.check_access(self.env["hotel.reservation"], "read")
        if self.date_to < self.date_from or (self.date_to - self.date_from).days > 366:
            raise UserError(self.env._("Choose a period of at most one year that ends after it starts."))
        Night = self.env["hotel.night"]
        stats = Night._day_stats(self.company_id, self.date_from, self.date_to, self.room_type_id)
        available = sum(s["rooms_total"] - s["rooms_blocked"] for s in stats.values())
        sold, revenue = sum(s["rooms_sold"] for s in stats.values()), sum(s["revenue"] for s in stats.values())
        self.write(dict(
            Night._ratios(self.company_id, available, sold, revenue), rooms_available=available, rooms_sold=sold, revenue=revenue,
            line_ids=[(5, 0, 0)] + [(0, 0, dict(row, date=day)) for day, row in stats.items()]))
        return {"type": "ir.actions.act_window", "name": self.env._("Occupancy, ADR and RevPAR"), "res_model": self._name,
                "view_mode": "form", "res_id": self.id, "target": "current"}

    def action_print(self):
        self.action_refresh()
        return self.env.ref("scidecs_hotel.report_occupancy").report_action(self)


class HotelOccupancyLine(models.TransientModel):
    _name = "hotel.occupancy.line"
    _description = "Occupancy Report Line"
    _order = "date"

    report_id = fields.Many2one("hotel.occupancy", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="report_id.currency_id")
    date = fields.Date(string="Night Of")
    rooms_total = fields.Integer(string="Rooms")
    rooms_blocked = fields.Integer(string="Out of Order")
    rooms_sold = fields.Integer(string="Sold")
    occupancy = fields.Float(string="Occupancy %", digits=(5, 1))
    revenue = fields.Monetary(string="Room Revenue")
    adr = fields.Monetary(string="ADR")
    revpar = fields.Monetary(string="RevPAR")
