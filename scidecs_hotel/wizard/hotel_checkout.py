# -*- coding: utf-8 -*-
from odoo import _
from odoo import api, fields, models
from odoo.exceptions import UserError


def payment_journals(env, company):
    """Cash, bank and card journals. Front desk staff have no accounting rights, hence sudo; names only."""
    return env["account.journal"].sudo().search([
        ("company_id", "=", company.id), ("type", "in", ("cash", "bank", "credit"))], order="sequence, type desc, id")


class HotelCheckout(models.TransientModel):
    _name = "hotel.checkout"
    _description = "Check Out"

    reservation_id = fields.Many2one("hotel.reservation", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="reservation_id.company_id")
    currency_id = fields.Many2one(related="reservation_id.currency_id")
    guest_id = fields.Many2one(related="reservation_id.guest_id")
    room_id = fields.Many2one(related="reservation_id.room_id")
    group_bill = fields.Boolean(compute="_compute_folios")
    folio_ids = fields.Many2many("hotel.folio", compute="_compute_folios", string="Folios")
    balance = fields.Monetary(compute="_compute_folios", string="Balance Due")
    unbilled_nights = fields.Integer(compute="_compute_folios")
    early = fields.Boolean(compute="_compute_folios")
    journal_ids = fields.Many2many("account.journal", compute="_compute_journal_ids")
    journal_id = fields.Many2one("account.journal", string="Paid By", domain="[('id', 'in', journal_ids)]",
                                 default=lambda self: payment_journals(self.env, self.env.company)[:1])
    leave_open = fields.Boolean(string="Leave the Balance Open", help="The invoice stays unpaid, for example for a company account.")
    create_invoice = fields.Boolean(string="Create the Invoice", default=True)

    @api.depends("reservation_id")
    def _compute_journal_ids(self):
        for rec in self:
            rec.journal_ids = payment_journals(self.env, rec.company_id)

    @api.depends("reservation_id")
    def _compute_folios(self):
        for rec in self:
            booking = rec.reservation_id
            today = self.env["hotel.property"]._today(booking.company_id)
            rec.group_bill = booking.group_id.single_bill
            rec.folio_ids = booking.folio_ids.filtered(lambda f: f.state == "open")
            rec.balance = sum(rec.folio_ids.mapped("balance"))
            rec.unbilled_nights = max(0, (today - booking.checkout_date).days) if booking else 0
            rec.early = bool(booking and today < booking.checkout_date)

    def action_check_out(self):
        self.ensure_one()
        booking = self.reservation_id
        booking._check_out()
        folios = booking.folio_ids.filtered(lambda f: f.state == "open")
        for folio in folios:
            due = folio.currency_id.compare_amounts(folio.balance, 0)
            if due and not self.leave_open:
                if not self.journal_id:
                    raise UserError(_("Choose how the balance is paid, or leave it open."))
                folio._register_payment(abs(folio.balance), self.journal_id.sudo(), "payment" if due > 0 else "refund")
            if folio.line_ids:
                if self.create_invoice:
                    folio.action_create_invoice()
            elif folio.currency_id.is_zero(folio.balance):
                folio.action_close()
        if len(folios) == 1:
            return folios._open_form()
        return {"type": "ir.actions.act_window_close"}
