# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models import compat
from .hotel_checkout import payment_journals


class HotelPayment(models.TransientModel):
    _name = "hotel.payment"
    _description = "Folio Payment"

    folio_id = fields.Many2one("hotel.folio", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="folio_id.company_id")
    currency_id = fields.Many2one(related="folio_id.currency_id")
    balance = fields.Monetary(related="folio_id.balance", string="Balance Due")
    kind = fields.Selection([("payment", "Payment or deposit"), ("refund", "Refund")], default="payment", required=True)
    amount = fields.Monetary(required=True)
    journal_ids = fields.Many2many("account.journal", compute="_compute_journal_ids")
    journal_id = fields.Many2one("account.journal", string="Paid By", required=True, domain="[('id', 'in', journal_ids)]",
                                 default=lambda self: payment_journals(self.env, self.env.company)[:1])
    reference = fields.Char(help="Receipt or card slip number.")

    @api.depends("folio_id")
    def _compute_journal_ids(self):
        for rec in self:
            rec.journal_ids = payment_journals(self.env, rec.company_id)

    def action_confirm(self):
        self.ensure_one()
        self.folio_id._register_payment(self.amount, self.journal_id.sudo(), self.kind, self.reference)
        return {"type": "ir.actions.act_window_close"}


class HotelFolioMove(models.TransientModel):
    _name = "hotel.folio.move"
    _description = "Split or Move Charges"

    folio_id = fields.Many2one("hotel.folio", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="folio_id.company_id")
    line_ids = fields.Many2many("hotel.folio.line", string="Charges", domain="[('folio_id', '=', folio_id)]")
    percent = fields.Float(string="Share to Move (%)", default=100.0, required=True)
    target = fields.Selection([("new", "A new folio"), ("existing", "Another open folio")], default="new", required=True)
    partner_id = fields.Many2one("res.partner", string="Bill To")
    target_folio_id = fields.Many2one(
        "hotel.folio", string="Target Folio", domain="[('state', '=', 'open'), ('company_id', '=', company_id), ('id', '!=', folio_id)]")

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if res.get("folio_id") and "line_ids" in fields_list and not res.get("line_ids"):
            res["line_ids"] = [(6, 0, self.env["hotel.folio"].browse(res["folio_id"]).line_ids.ids)]
        return res

    def action_move(self):
        self.ensure_one()
        source, lines = self.folio_id, self.line_ids
        compat.check_access(source, "write")
        source._check_open()
        if not lines or lines.folio_id != source:
            raise UserError(self.env._("Choose the charges to move."))
        if not 0 < self.percent <= 100:
            raise UserError(self.env._("The share must be above 0 and at most 100."))
        if self.target == "existing":
            target = self.target_folio_id
            if not target or target == source or target.company_id != source.company_id:
                raise UserError(self.env._("Choose another open folio of this property."))
            compat.check_access(target, "write")
            target._check_open()
        else:
            if not self.partner_id:
                raise UserError(self.env._("Choose who pays the new folio."))
            target = self.env["hotel.folio"].create({
                "reservation_id": source.reservation_id.id, "group_id": source.group_id.id, "guest_id": source.guest_id.id,
                "partner_id": self.partner_id.id, "company_id": source.company_id.id})
        # Moving is not a discount: the sum of both folios stays the same, so front desk may do it (sudo).
        for line in lines.sudo():
            if self.percent == 100:
                line.folio_id = target
                continue
            part = line.currency_id.round(line.price_unit * self.percent / 100.0)
            rest = line.currency_id.round(line.price_unit - part)
            line.copy({"folio_id": target.id, "price_unit": part, "night_id": False,
                       "name": self.env._("%(name)s (share %(share)g%%)", name=line.name, share=self.percent)})
            line.price_unit = rest
        body = self.env._("%(count)s charges (%(share)g%%) moved from %(from_folio)s to %(to_folio)s.", count=len(lines),
                          share=self.percent, from_folio=source.name, to_folio=target.name)
        source.message_post(body=body)
        target.message_post(body=body)
        return target._open_form()
