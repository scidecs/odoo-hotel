# -*- coding: utf-8 -*-
from odoo import _
import logging
import re
from datetime import timedelta

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

ID_TYPES = [("passport", "Passport"), ("national_id", "National ID"), ("driving_license", "Driving licence"),
            ("voter_id", "Voter ID"), ("other", "Other")]


def mask(number):
    number = (number or "").strip()
    if not number:
        return False
    return "\u2022" * 4 + (number[-4:] if len(number) > 6 else number[-1:])


class HotelGuest(models.Model):
    """A guest is an Odoo contact with hotel details: name, phone, email and address live on the contact."""
    _name = "hotel.guest"
    _description = "Guest"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _inherits = {"res.partner": "partner_id"}
    _order = "id desc"
    _rec_names_search = ["name", "phone", "email"]

    partner_id = fields.Many2one("res.partner", string="Linked Contact", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one("res.company", string="Property", required=True, index=True,
                                 default=lambda self: self.env.company)
    active = fields.Boolean(default=True)
    nationality_id = fields.Many2one("res.country", string="Nationality")
    id_type = fields.Selection(ID_TYPES, string="ID Type", groups="scidecs_hotel.group_hotel_frontdesk")
    id_number = fields.Char(string="ID Number", groups="scidecs_hotel.group_hotel_frontdesk", copy=False)
    id_number_masked = fields.Char(string="ID No.", compute="_compute_id_number_masked", compute_sudo=True)
    vip = fields.Boolean(string="VIP", tracking=True)
    do_not_rent = fields.Boolean(string="Do Not Rent", tracking=True,
                                 help="Only a hotel manager can book this guest.")
    preferences = fields.Text(string="Preferences and Notes")
    reservation_ids = fields.One2many("hotel.reservation", "guest_id", string="Stays")
    stay_count = fields.Integer(compute="_compute_stays", string="Past Stays")
    last_checkout = fields.Date(compute="_compute_stays", string="Last Check-out")

    @api.depends("id_number")
    def _compute_id_number_masked(self):
        for guest in self:
            guest.id_number_masked = mask(guest.id_number)

    @api.depends("reservation_ids.state", "reservation_ids.checkout_date")
    def _compute_stays(self):
        for guest in self:
            past = guest.reservation_ids.filtered(lambda r: r.state == "checked_out")
            guest.stay_count = len(past)
            guest.last_checkout = max(past.mapped("checkout_date"), default=False)

    @api.model_create_multi
    def create(self, vals_list):
        guests = super().create(vals_list)
        for guest, vals in zip(guests, vals_list):
            if not vals.get("partner_id") and not guest.partner_id.company_id:
                guest.partner_id.sudo().company_id = guest.company_id
        return guests

    @api.model
    def _find_by_phone(self, phone, company):
        digits = re.sub(r"\D", "", phone or "")
        if len(digits) < 7:
            return self.browse()
        tail = digits[-10:]
        # The stored number may contain spaces, so compare digits only.
        return self.search([("company_id", "=", company.id), ("phone", "like", tail[-4:])]).filtered(
            lambda g: re.sub(r"\D", "", g.phone or "").endswith(tail))[:1]

    @api.model
    def _erase_old_ids(self, prop):
        if prop.id_retention_days <= 0:
            return
        cutoff = prop._now().date() - timedelta(days=prop.id_retention_days)
        guests = self.sudo().with_context(active_test=False).search(
            [("company_id", "=", prop.company_id.id), ("id_number", "!=", False)])

        def due(guest):
            if guest.reservation_ids.filtered(lambda r: r.state in ("confirmed", "checked_in")):
                return False
            return (guest.last_checkout or guest.create_date.date()) < cutoff

        guests = guests.filtered(due)
        guests.action_erase_id()
        if guests:
            _logger.info("Hotel: erased the ID numbers of %s guests after the retention period", len(guests))

    def action_erase_id(self):
        self.write({"id_number": False, "id_type": False})
        for guest in self:
            guest.message_post(body=_("ID number erased."))

    def action_new_booking(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": _("New Booking"), "res_model": "hotel.quick.booking",
                "view_mode": "form", "target": "new", "context": {"default_guest_id": self.id}}
