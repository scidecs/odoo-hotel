# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError


class HotelStayChange(models.TransientModel):
    _name = "hotel.stay.change"
    _description = "Move Room or Change Departure"

    reservation_id = fields.Many2one("hotel.reservation", required=True, ondelete="cascade")
    kind = fields.Selection([("room", "Move room"), ("dates", "Change departure")], required=True, default="room")
    company_id = fields.Many2one(related="reservation_id.company_id")
    room_id = fields.Many2one(related="reservation_id.room_id", string="Current Room")
    old_checkout = fields.Date(related="reservation_id.checkout_date", string="Current Departure")
    free_room_ids = fields.Many2many("hotel.room", compute="_compute_free_room_ids")
    new_room_id = fields.Many2one("hotel.room", string="New Room", domain="[('id', 'in', free_room_ids)]")
    reprice = fields.Boolean(string="Charge the New Room Type's Price",
                             help="Off: the guest keeps the price agreed for the old room, as with a free upgrade.")
    checkout_date = fields.Date(string="New Departure")
    reason = fields.Char()

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        booking = self.env["hotel.reservation"].browse(res.get("reservation_id"))
        if booking and "checkout_date" in fields_list:
            res["checkout_date"] = booking.checkout_date
        return res

    @api.depends("reservation_id")
    def _compute_free_room_ids(self):
        for rec in self:
            booking = rec.reservation_id
            start = booking.checkin_date
            if booking.state == "checked_in":
                start = max(start, self.env["hotel.property"]._today(booking.company_id))
            rec.free_room_ids = self.env["hotel.room"]._free_rooms(
                booking.company_id, start, booking.checkout_date, ignore=booking) - booking.room_id

    def action_apply(self):
        self.ensure_one()
        booking = self.reservation_id
        if booking.state not in ("confirmed", "checked_in"):
            raise UserError(self.env._("This stay is over."))
        if self.kind == "room":
            self._move(booking)
        else:
            today = self.env["hotel.property"]._today(booking.company_id)
            if not self.checkout_date:
                raise UserError(self.env._("Choose the new departure date."))
            if booking.state == "checked_in" and self.checkout_date < today:
                raise UserError(self.env._("The new departure can't be in the past."))
            if booking.state == "checked_in" and self.checkout_date <= booking.checkin_date:
                raise UserError(self.env._("Use Check Out for a guest who leaves on the day of arrival."))
            booking.write({"checkout_date": self.checkout_date})
        if self.reason:
            booking.message_post(body=self.reason)
        return {"type": "ir.actions.act_window_close"}

    def _move(self, booking):
        room, old = self.new_room_id, booking.room_id
        if not room:
            raise UserError(self.env._("Choose the new room."))
        in_house = booking.state == "checked_in"
        if in_house:
            prop = self.env["hotel.property"]._get(booking.company_id)
            if booking.checkout_date <= prop._now().date():
                raise UserError(self.env._("The guest leaves today. Change the departure first, then move the room."))
            if self.env["hotel.reservation"].search_count(
                    [("room_id", "=", room.id), ("state", "=", "checked_in")], limit=1):
                raise UserError(self.env._("Another guest is still in room %s.", room.name))
            if prop.clean_only and room.hk_state in ("dirty", "cleaning"):
                raise UserError(self.env._("Room %s is not clean yet.", room.name))
        vals = {"room_id": room.id}
        if self.reprice and room.room_type_id != booking.room_type_id:
            vals["room_type_id"] = room.room_type_id.id
        booking.with_context(hotel_stay_step=True).write(vals)
        if in_house and old:
            old.sudo().write({"hk_state": "dirty"})
