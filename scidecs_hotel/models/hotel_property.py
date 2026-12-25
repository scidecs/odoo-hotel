# -*- coding: utf-8 -*-
from odoo import _
from odoo import api, fields, models
from odoo.addons.base.models.res_partner import _tz_get

from . import compat


class HotelProperty(models.Model):
    """Hotel settings of one company. One company is one property."""
    _name = "hotel.property"
    _description = "Property Settings"
    _rec_name = "company_id"

    company_id = fields.Many2one("res.company", string="Property", required=True, readonly=True, ondelete="cascade",
                                 default=lambda self: self.env.company)
    tz = fields.Selection(_tz_get, string="Time Zone", required=True,
                          default=lambda self: self.env.context.get("tz") or self.env.user.tz or "UTC",
                          help="Decides which day it is at the hotel: arrivals, departures and nights use this.")
    checkin_time = fields.Float(string="Check-in From", default=14.0)
    checkout_time = fields.Float(string="Check-out By", default=11.0)
    rate_plan_id = fields.Many2one("hotel.rate.plan", string="Default Rate Plan",
                                   domain="[('company_id', '=', company_id)]")
    room_product_id = fields.Many2one(
        "product.product", string="Room Charge Product", domain="[('type', '=', 'service')]",
        default=lambda self: self.env.ref("scidecs_hotel.product_room_charge", raise_if_not_found=False),
        help="Decides the income account of room charges, unless a room type has its own product.")
    price_manager_only = fields.Boolean(string="Only Managers Set Prices",
                                        help="Front desk users book at rate plan prices and can't type their own.")
    clean_only = fields.Boolean(string="Check In to Clean Rooms Only",
                                help="Refuse check-in while the room is marked dirty or being cleaned.")
    require_id = fields.Boolean(string="ID Needed at Check-in",
                                help="Refuse check-in until the guest's ID type and number are filled in.")
    id_retention_days = fields.Integer(
        string="Erase ID Numbers After (days)", default=0,
        help="ID numbers are erased this many days after the guest's last check-out. 0 keeps them until you "
             "erase them. Check how long your law asks you to keep them.")
    auto_close = fields.Boolean(string="Run End of Day Automatically",
                                help="Every morning, post the room charges of the night before.")
    supply_at_hotel = fields.Boolean(
        string="Place of Supply Is the Hotel",
        help="India only: put the hotel's own state as place of supply on invoices, whatever state the guest "
             "comes from. Ask your accountant.")
    is_india = fields.Boolean(compute="_compute_is_india")
    card_text = fields.Text(string="Registration Card Text", translate=True,
                            default="I agree to the house rules and to settle my bill before departure.")

    compat.sql_constraints(locals(), (
        "company_uniq", "unique(company_id)", "This property already has its settings."),
        ("retention_positive", "check(id_retention_days >= 0)", "The number of days can't be negative."))

    def _compute_is_india(self):
        for rec in self:
            rec.is_india = "l10n_in_state_id" in self.env["account.move"]._fields \
                and rec.company_id.account_fiscal_country_id.code == "IN"

    @api.depends("company_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = rec.company_id.name

    @api.model
    def _get(self, company=None):
        """Settings of ``company``, created with defaults the first time. Read-only use, hence sudo."""
        company = company or self.env.company
        Property = self.sudo().with_company(company)
        return Property.search([("company_id", "=", company.id)], limit=1) or Property.create(
            {"company_id": company.id})

    @api.model
    def _today(self, company=None):
        return self._get(company)._now().date()

    @api.model
    def _setup_crons(self):
        """Odoo 17 runs a scheduled action once unless told to repeat it; later versions always repeat."""
        crons = self.env.ref("scidecs_hotel.cron_hotel_daily") | self.env.ref("scidecs_hotel.cron_scidecs_usage")
        if "numbercall" in crons._fields:
            crons.write({"numbercall": -1})

    def _now(self):
        return fields.Datetime.context_timestamp(self.with_context(tz=self.tz or "UTC"), fields.Datetime.now())

    @api.model
    def action_open_settings(self):
        return {
            "type": "ir.actions.act_window", "name": _("Property Settings"), "res_model": "hotel.property",
            "view_mode": "form", "res_id": self._get().id,
        }

    @api.model
    def _cron_daily(self):
        """Automatic end of day and the erasing of old ID numbers."""
        for company in self.env["res.company"].search([]):
            prop = self.search([("company_id", "=", company.id)], limit=1)
            if not prop:
                continue
            prop = prop.with_company(company)
            if prop.auto_close and prop._now().hour >= 4:
                yesterday = fields.Date.subtract(prop._now().date(), days=1)
                Close = self.env["hotel.day.close"].with_company(company)
                close = Close.search([("company_id", "=", company.id), ("date", "=", yesterday)], limit=1)
                if close.state != "done":
                    (close or Close.create({"company_id": company.id, "date": yesterday}))._run()
            self.env["hotel.guest"].with_company(company)._erase_old_ids(prop)
