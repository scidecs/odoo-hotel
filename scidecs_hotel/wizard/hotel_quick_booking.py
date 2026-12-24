# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.hotel_guest import ID_TYPES


class HotelQuickBooking(models.TransientModel):
    """One short screen: dates, room, guest, done."""
    _name = "hotel.quick.booking"
    _description = "New Booking"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    checkin_date = fields.Date(string="Arrival", required=True, default=lambda self: self.env["hotel.property"]._today())
    nights = fields.Integer(default=1, required=True)
    checkout_date = fields.Date(string="Departure", required=True, compute="_compute_checkout_date",
                                inverse="_inverse_checkout_date")
    room_type_id = fields.Many2one("hotel.room.type", string="Room Type", required=True,
                                   domain="[('company_id', '=', company_id)]",
                                   default=lambda self: self._default_room_type())
    free_room_ids = fields.Many2many("hotel.room", compute="_compute_free_room_ids")
    free_count = fields.Integer(compute="_compute_free_room_ids", string="Free Rooms")
    room_id = fields.Many2one("hotel.room", string="Room", domain="[('id', 'in', free_room_ids)]",
                              compute="_compute_room_id", store=True, readonly=False)
    adults = fields.Integer(default=2, required=True)
    children = fields.Integer(default=0)
    rate_plan_id = fields.Many2one("hotel.rate.plan", string="Rate Plan", domain="[('company_id', '=', company_id)]",
                                   default=lambda self: self.env["hotel.property"]._get().rate_plan_id)
    manual_price = fields.Boolean(string="Fixed Price")
    nightly_price = fields.Monetary(string="Agreed Nightly Price")
    price_summary = fields.Char(compute="_compute_price_summary", string="Price")
    guest_id = fields.Many2one("hotel.guest", string="Returning Guest", domain="[('company_id', '=', company_id)]")
    guest_name = fields.Char(string="Guest Name")
    guest_phone = fields.Char(string="Phone")
    guest_email = fields.Char(string="Email")
    guest_id_type = fields.Selection(ID_TYPES, string="ID Type")
    guest_id_number = fields.Char(string="ID Number")
    source = fields.Selection(selection=lambda self: self.env["hotel.reservation"]._fields["source"].selection,
                              default="walk_in", string="Booked Through")
    note = fields.Char(string="Requests")
    can_check_in = fields.Boolean(compute="_compute_can_check_in")

    @api.model
    def _default_room_type(self):
        room = self.env["hotel.room"].browse(self.env.context.get("default_room_id"))
        return room.room_type_id or self.env["hotel.room"].search([("company_id", "=", self.env.company.id)], limit=1).room_type_id

    @api.depends("checkin_date", "nights")
    def _compute_checkout_date(self):
        for rec in self:
            rec.checkout_date = rec.checkin_date and rec.checkin_date + timedelta(days=min(max(rec.nights, 1), 730))

    @api.onchange("checkout_date")
    def _inverse_checkout_date(self):
        for rec in self:
            if rec.checkin_date and rec.checkout_date:
                rec.nights = max((rec.checkout_date - rec.checkin_date).days, 1)

    @api.depends("checkin_date", "checkout_date", "room_type_id", "company_id")
    def _compute_free_room_ids(self):
        for rec in self:
            rec.free_room_ids = self.env["hotel.room"]._free_rooms(
                rec.company_id, rec.checkin_date, rec.checkout_date, rec.room_type_id) if rec.room_type_id else False
            rec.free_count = len(rec.free_room_ids)

    @api.depends("free_room_ids")
    def _compute_room_id(self):
        """Keep the chosen room while it is free, else take the first one that is ready."""
        for rec in self:
            free = rec.free_room_ids._origin
            if rec.room_id._origin not in free or not rec.room_id:
                rec.room_id = (free.filtered(lambda r: r.hk_state in ("clean", "inspected")) or free)[:1]

    @api.depends("checkin_date")
    def _compute_can_check_in(self):
        for rec in self:
            rec.can_check_in = rec.checkin_date == self.env["hotel.property"]._today(rec.company_id)

    def _booking_vals(self):
        return {"company_id": self.company_id.id, "checkin_date": self.checkin_date, "checkout_date": self.checkout_date,
                "room_type_id": self.room_type_id.id, "room_id": self.room_id.id, "adults": self.adults,
                "children": self.children, "rate_plan_id": self.rate_plan_id.id, "manual_price": self.manual_price,
                "nightly_price": self.nightly_price if self.manual_price else 0.0}

    @api.depends("checkin_date", "checkout_date", "room_type_id", "rate_plan_id", "manual_price", "nightly_price",
                 "adults", "children")
    def _compute_price_summary(self):
        for rec in self:
            draft = self.env["hotel.reservation"].new(dict(rec._booking_vals(), room_id=False))
            rec.price_summary = draft._summarise([draft._night_price(day) for day in draft._stay_days()])

    @api.onchange("guest_phone")
    def _onchange_guest_phone(self):
        if self.guest_phone and not self.guest_id:
            guest = self.env["hotel.guest"]._find_by_phone(self.guest_phone, self.company_id)
            if guest:
                self.guest_id = guest
                return {"warning": {"title": self.env._("Returning guest"), "type": "notification", "message": self.env._(
                    "%s has this phone number and is filled in.", guest.name)}}

    def _book(self):
        self.ensure_one()
        guest = self.guest_id
        id_vals = {"id_type": self.guest_id_type, "id_number": self.guest_id_number} if self.guest_id_number else {}
        if not guest:
            if not (self.guest_name or "").strip():
                raise UserError(self.env._("Type the guest's name or choose a returning guest."))
            guest = self.env["hotel.guest"].with_company(self.company_id).create(dict(
                id_vals, name=self.guest_name.strip(), phone=self.guest_phone, email=self.guest_email,
                company_id=self.company_id.id))
        elif id_vals:
            guest.write(id_vals)
        booking = self.env["hotel.reservation"].create(dict(
            self._booking_vals(), guest_id=guest.id, source=self.source, note=self.note))
        # No copy of the ID number stays behind in this temporary screen.
        self.guest_id_number = False
        return booking

    def _open(self, booking):
        return {"type": "ir.actions.act_window", "name": booking.name, "res_model": "hotel.reservation", "view_mode": "form",
                "views": [[False, "form"]], "res_id": booking.id}

    def action_book(self):
        return self._open(self._book())

    def action_book_check_in(self):
        booking = self._book()
        booking.action_check_in()
        return self._open(booking)
