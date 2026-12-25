# -*- coding: utf-8 -*-
from odoo import _
from odoo import api, fields, models
from odoo.exceptions import UserError


class HotelGroupRooms(models.TransientModel):
    _name = "hotel.group.rooms"
    _description = "Add Rooms to a Group"

    group_id = fields.Many2one("hotel.group", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="group_id.company_id")
    currency_id = fields.Many2one(related="company_id.currency_id")
    room_type_id = fields.Many2one("hotel.room.type", required=True, domain="[('company_id', '=', company_id)]")
    count = fields.Integer(string="Number of Rooms", default=1, required=True)
    free_count = fields.Integer(compute="_compute_free_count", string="Free Rooms")
    adults = fields.Integer(string="Adults per Room", default=2, required=True)
    children = fields.Integer(string="Children per Room", default=0)
    rate_plan_id = fields.Many2one("hotel.rate.plan", domain="[('company_id', '=', company_id)]",
                                   default=lambda self: self.env["hotel.property"]._get().rate_plan_id)
    manual_price = fields.Boolean(string="Fixed Price")
    nightly_price = fields.Monetary(string="Agreed Nightly Price")

    def _free(self):
        group = self.group_id
        return self.env["hotel.room"]._free_rooms(group.company_id, group.checkin_date, group.checkout_date, self.room_type_id)

    @api.depends("group_id", "room_type_id")
    def _compute_free_count(self):
        for rec in self:
            rec.free_count = len(rec._free()) if rec.room_type_id else 0

    def action_add(self):
        self.ensure_one()
        group, rooms = self.group_id, self._free()
        if not 1 <= self.count <= 100:
            raise UserError(_("Add between 1 and 100 rooms at a time."))
        if self.count > len(rooms):
            raise UserError(_(
                "Only %(free)s %(type)s rooms are free for the whole stay.", free=len(rooms), type=self.room_type_id.name))
        self.env["hotel.reservation"].create([{
            "group_id": group.id, "guest_id": group.guest_id.id, "company_id": group.company_id.id,
            "checkin_date": group.checkin_date, "checkout_date": group.checkout_date,
            "room_type_id": self.room_type_id.id, "room_id": room.id, "adults": self.adults, "children": self.children,
            "rate_plan_id": self.rate_plan_id.id, "manual_price": self.manual_price,
            "nightly_price": self.nightly_price if self.manual_price else 0.0, "source": "other",
        } for room in rooms[:self.count]])
        return {"type": "ir.actions.act_window_close"}
