# -*- coding: utf-8 -*-
from psycopg2 import errors

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from . import compat


class HotelNight(models.Model):
    """One night of one booking, or of one out-of-order period.

    The unique index on room and date is what makes a double booking impossible, also when two people book at
    the same moment. Nights that no longer hold the room (cancelled, left early) are marked released.
    """
    _name = "hotel.night"
    _description = "Night"
    _order = "date, id"

    date = fields.Date(string="Night", required=True, index=True, readonly=True)
    reservation_id = fields.Many2one("hotel.reservation", string="Booking", ondelete="cascade", index=True, readonly=True)
    block_id = fields.Many2one("hotel.room.block", ondelete="cascade", index=True, readonly=True)
    room_id = fields.Many2one("hotel.room", string="Room", ondelete="restrict", readonly=True)
    room_type_id = fields.Many2one("hotel.room.type", string="Room Type", required=True, ondelete="restrict",
                                   readonly=True, index=True)
    company_id = fields.Many2one("res.company", required=True, index=True, readonly=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    price = fields.Monetary()
    price_manual = fields.Boolean(string="Price Changed by Hand", readonly=True)
    price_untaxed = fields.Monetary(string="Before Tax", readonly=True)
    released = fields.Boolean(readonly=True, default=False)
    folio_line_id = fields.Many2one("hotel.folio.line", string="Folio Charge", readonly=True, ondelete="set null",
                                    copy=False, index=True)
    posted = fields.Boolean(string="Charged", compute="_compute_posted", store=True)

    compat.sql_constraints(locals(), (
        "reservation_date_uniq", "unique(reservation_id, date)", "A booking has each night only once."))

    def init(self):
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS hotel_night_room_date_uniq
                ON hotel_night (room_id, date) WHERE room_id IS NOT NULL AND released IS NOT TRUE""")

    @api.depends("folio_line_id")
    def _compute_posted(self):
        for night in self:
            night.posted = bool(night.folio_line_id)

    def write(self, vals):
        if not self.env.su:
            if set(vals) != {"price"}:
                raise AccessError(self.env._("Only the price of a night can be changed here."))
            compat.check_access(self, "write")
            if any(night.posted for night in self):
                raise UserError(self.env._("This night is already on the folio. Remove the charge there first."))
            if vals["price"] < 0:
                raise UserError(self.env._("Prices can't be negative."))
            vals = dict(vals, price_manual=True)
            res = super(HotelNight, self.sudo()).write(vals)
            self.sudo()._set_untaxed()
            return res
        return super().write(vals)

    def _set_untaxed(self):
        for night in self.filtered("reservation_id"):
            room_type = night.reservation_id.room_type_id
            night.price_untaxed = compat.compute_taxes(
                room_type._room_taxes(night.price), night.price, night.currency_id,
                mode=compat.document_tax_mode(night.company_id))["total_excluded"]

    @api.model
    def _check_room_free(self, room, date_from, date_to, reservation=None):
        domain = [("room_id", "=", room.id), ("released", "=", False), ("date", ">=", date_from), ("date", "<", date_to)]
        if reservation:
            domain += ["|", ("reservation_id", "=", False), ("reservation_id", "!=", reservation.id)]
        clash = self.sudo().search(domain, limit=1)
        if clash:
            day = clash.date.strftime("%d %b %Y")
            if clash.block_id:
                raise ValidationError(self.env._(
                    "Room %(room)s is out of order on %(day)s (%(reason)s).",
                    room=room.name, day=day, reason=clash.block_id.reason))
            raise ValidationError(self.env._(
                "Room %(room)s is already booked on the night of %(day)s (%(booking)s, %(guest)s).",
                room=room.name, day=day, booking=clash.reservation_id.name, guest=clash.reservation_id.guest_id.name))

    @api.model
    def _guarded(self, function):
        """Run ``function`` and turn a clash found by the database into a clear message."""
        try:
            with self.env.cr.savepoint():
                result = function()
                self.env.flush_all()
                return result
        except errors.UniqueViolation as err:
            raise ValidationError(self.env._(
                "Someone else has just booked this room for one of these nights. Choose another room.")) from err

    @api.model
    def _create_guarded(self, vals_list):
        return self._guarded(lambda: self.create(vals_list))

    def _post_charges(self):
        """Put each night on the guest's folio, once. Safe to call again."""
        Line = self.env["hotel.folio.line"].sudo()
        lines = Line
        nights = self.sudo().filtered(lambda n: n.reservation_id and not n.folio_line_id)
        if not nights:
            return lines
        # Two end-of-day runs at once: the second waits here, is repeated by Odoo and finds nothing left to post.
        self.env.flush_all()
        self.env.cr.execute("UPDATE hotel_night SET write_date = write_date WHERE id IN %s", (tuple(sorted(nights.ids)),))
        for night in nights.sorted("date"):
            reservation = night.reservation_id
            line = Line.with_company(night.company_id).create({
                "folio_id": reservation._get_folio().id, "kind": "room", "night_id": night.id,
                "reservation_id": reservation.id, "date": night.date, "price_unit": night.price, "quantity": 1,
                "product_id": reservation.room_type_id._room_product().id,
                "name": self.env._("Room %(room)s, night of %(day)s",
                                   room=night.room_id.name or night.room_type_id.name,
                                   day=night.date.strftime("%d %b %Y")),
                "tax_ids": [(6, 0, reservation.room_type_id._room_taxes(night.price).ids)],
            })
            night.folio_line_id = line
            lines |= line
        return lines
