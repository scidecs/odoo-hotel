# -*- coding: utf-8 -*-
from odoo import _
from odoo import api, fields, models
from odoo.exceptions import UserError


class HotelGroup(models.Model):
    _name = "hotel.group"
    _description = "Group Booking"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "checkin_date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="Group Name", required=True, tracking=True)
    guest_id = fields.Many2one("hotel.guest", string="Contact Person", required=True, check_company=True)
    partner_id = fields.Many2one("res.partner", string="Bill To",
                                 help="Who pays the group bill. Empty: the contact person.")
    checkin_date = fields.Date(string="Arrival", required=True,
                               default=lambda self: self.env["hotel.property"]._today())
    checkout_date = fields.Date(string="Departure", required=True,
                                default=lambda self: fields.Date.add(self.env["hotel.property"]._today(), days=1))
    single_bill = fields.Boolean(string="One Bill for the Group", default=True,
                                 help="Room charges of every room go on one group folio.")
    folio_id = fields.Many2one("hotel.folio", string="Group Folio", readonly=True, copy=False)
    reservation_ids = fields.One2many("hotel.reservation", "group_id", string="Rooms")
    room_count = fields.Integer(compute="_compute_counts", string="Rooms Booked")
    in_house_count = fields.Integer(compute="_compute_counts", string="In House")
    note = fields.Text()
    company_id = fields.Many2one("res.company", string="Property", required=True, index=True,
                                 default=lambda self: self.env.company)

    @api.depends("reservation_ids.state")
    def _compute_counts(self):
        for group in self:
            live = group.reservation_ids.filtered(lambda r: r.state not in ("cancelled", "no_show"))
            group.room_count = len(live)
            group.in_house_count = len(live.filtered(lambda r: r.state == "checked_in"))

    def write(self, vals):
        if "single_bill" in vals and any(
                g.single_bill != vals["single_bill"] and g.reservation_ids.folio_ids | g.folio_id for g in self):
            raise UserError(_("Charges or payments are already posted. Move them between folios instead."))
        return super().write(vals)

    def _get_folio(self):
        self.ensure_one()
        if not self.folio_id or self.folio_id.state != "open":
            self.sudo().folio_id = self.env["hotel.folio"].sudo().with_company(self.company_id).create({
                "group_id": self.id, "guest_id": self.guest_id.id, "company_id": self.company_id.id,
                "partner_id": (self.partner_id or self.guest_id.partner_id).id})
        return self.folio_id

    def action_open_folio(self):
        self.ensure_one()
        return self._get_folio()._open_form()

    def action_check_in_all(self):
        for group in self:
            today = self.env["hotel.property"]._today(group.company_id)
            arriving = group.reservation_ids.filtered(lambda r: r.state == "confirmed" and r.checkin_date <= today)
            if not arriving:
                raise UserError(_("No room of this group arrives today."))
            arriving.action_check_in()

    def action_cancel_all(self):
        for group in self:
            group.reservation_ids.filtered(lambda r: r.state == "confirmed").action_cancel()
