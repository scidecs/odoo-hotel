# -*- coding: utf-8 -*-
import re

from odoo import api, fields, models
from odoo.exceptions import UserError


class HotelRoomSetup(models.TransientModel):
    """Create all rooms of a small hotel in one go."""
    _name = "hotel.room.setup"
    _description = "Set Up Rooms"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    line_ids = fields.One2many("hotel.room.setup.line", "setup_id", string="Rooms", default=lambda self: self._default_lines())

    @api.model
    def _default_lines(self):
        if self.env["hotel.room"].search_count([("company_id", "=", self.env.company.id)], limit=1):
            return []
        return [(0, 0, {"type_name": self.env._("Standard Double"), "first_number": "101", "count": 5, "floor": "1", "price": 2500}),
                (0, 0, {"type_name": self.env._("Deluxe"), "first_number": "201", "count": 3, "floor": "2", "price": 4000})]

    def action_create(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(self.env._("Add at least one line."))
        base = {"company_id": self.company_id.id}
        Type, Floor, Room = self.env["hotel.room.type"], self.env["hotel.floor"], self.env["hotel.room"]
        for line in self.line_ids:
            match = re.fullmatch(r"(.*?)(\d+)", (line.first_number or "").strip())
            if not match:
                raise UserError(self.env._("The first room number must end with a number, for example 101 or A1."))
            if not 1 <= line.count <= 200:
                raise UserError(self.env._("Create between 1 and 200 rooms per line."))
            name = line.type_name.strip()
            room_type = Type.search([("company_id", "=", self.company_id.id), ("name", "=", name)], limit=1) or Type.create(
                dict(base, name=name, price=line.price, base_occupancy=line.guests, max_occupancy=line.guests + line.extra_beds))
            floor = Floor
            if (line.floor or "").strip():
                floor = Floor.search([("company_id", "=", self.company_id.id), ("name", "=", line.floor.strip())], limit=1) \
                    or Floor.create(dict(base, name=line.floor.strip()))
            prefix, first = match.groups()
            Room.create([dict(base, name="%s%s" % (prefix, str(int(first) + i).zfill(len(first))), sequence=int(first) + i,
                              room_type_id=room_type.id, floor_id=floor.id) for i in range(line.count)])
        return {"type": "ir.actions.client", "tag": "scidecs_hotel.board", "name": self.env._("Room Board"), "target": "main"}


class HotelRoomSetupLine(models.TransientModel):
    _name = "hotel.room.setup.line"
    _description = "Rooms to Create"

    setup_id = fields.Many2one("hotel.room.setup", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="setup_id.currency_id")
    type_name = fields.Char(string="Room Type", required=True)
    price = fields.Monetary(string="Nightly Price")
    guests = fields.Integer(string="Guests Included", default=2, required=True)
    extra_beds = fields.Integer(string="Extra Guests Allowed", default=1)
    first_number = fields.Char(string="First Room No.", required=True)
    count = fields.Integer(string="Number of Rooms", default=1, required=True)
    floor = fields.Char()
