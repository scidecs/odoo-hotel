# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import formatLang

from . import compat


class HotelFolio(models.Model):
    """The running bill of a guest or a group. It becomes one Odoo invoice."""
    _name = "hotel.folio"
    _description = "Guest Folio"
    _inherit = ["mail.thread"]
    _order = "id desc"
    _check_company_auto = True

    name = fields.Char(string="Folio No.", required=True, copy=False, readonly=True, default="New", index=True)
    reservation_id = fields.Many2one("hotel.reservation", string="Booking", readonly=True, index=True,
                                     ondelete="restrict", check_company=True)
    group_id = fields.Many2one("hotel.group", string="Group", readonly=True, index=True, ondelete="restrict",
                               check_company=True)
    guest_id = fields.Many2one("hotel.guest", string="Guest", readonly=True, check_company=True, index=True)
    room_id = fields.Many2one(related="reservation_id.room_id", string="Room")
    is_main = fields.Boolean(readonly=True, copy=False, help="Takes the room charges of its booking.")
    partner_id = fields.Many2one("res.partner", string="Bill To", required=True, tracking=True, ondelete="restrict")
    state = fields.Selection([("open", "Open"), ("invoiced", "Invoiced"), ("closed", "Closed")],
                             default="open", required=True, readonly=True, tracking=True, copy=False)
    line_ids = fields.One2many("hotel.folio.line", "folio_id", string="Charges", copy=False)
    payment_ids = fields.One2many("account.payment", "hotel_folio_id", string="Payments", readonly=True)
    invoice_id = fields.Many2one("account.move", string="Invoice", readonly=True, copy=False, index=True)
    amount_untaxed = fields.Monetary(string="Before Tax", compute="_compute_amounts", store=True)
    amount_tax = fields.Monetary(string="Tax", compute="_compute_amounts", store=True)
    amount_total = fields.Monetary(string="Total", compute="_compute_amounts", store=True)
    amount_paid = fields.Monetary(string="Paid", compute="_compute_balance", store=True)
    balance = fields.Monetary(string="Balance Due", compute="_compute_balance", store=True,
                              help="Negative: the guest gets money back.")
    # Odoo 20 only: whether prices include tax, fixed when the folio is opened so its totals can't change later.
    tax_mode = fields.Char(readonly=True, copy=False)
    company_id = fields.Many2one("res.company", string="Property", required=True, index=True, readonly=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            company = self.env["res.company"].browse(vals.get("company_id") or self.env.company.id)
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].with_company(company).next_by_code("hotel.folio") or "New"
            vals["tax_mode"] = compat.document_tax_mode(company.sudo())
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and {"state", "invoice_id", "company_id", "tax_mode", "is_main"} & set(vals):
            raise AccessError(self.env._("Use the buttons on the folio."))
        if "partner_id" in vals:
            for folio in self.filtered(lambda f: f.partner_id.id != vals["partner_id"]):
                if folio.state != "open":
                    raise UserError(self.env._("%s is already invoiced.", folio.name))
                if folio.sudo().payment_ids.filtered(lambda p: p.state not in ("draft", "canceled", "rejected")):
                    raise UserError(self.env._(
                        "A payment is already recorded for %s. Move the charges to a new folio to bill someone else.",
                        folio.partner_id.name))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_empty(self):
        for folio in self:
            if folio.line_ids or folio.sudo().payment_ids or folio.invoice_id:
                raise UserError(self.env._("%s has charges or payments and can't be deleted.", folio.name))

    # ------------------------------------------------------------------ amounts
    def _tax_totals(self):
        """Totals from Odoo's own invoice tax engine, so the invoice gives exactly the same figures."""
        self.ensure_one()
        Tax = self.env["account.tax"].sudo()
        base_lines = []
        for line in self.line_ids.sorted(lambda l: (l.date, l.id or l._origin.id or 0)):
            values = {"tax_ids": line.tax_ids, "quantity": line.quantity, "price_unit": line.price_unit,
                      "currency_id": self.currency_id, "partner_id": self.partner_id, "product_id": line.product_id,
                      "rate": 1.0}
            if self.tax_mode:
                values["document_tax_mode"] = self.tax_mode
            base_lines.append(Tax._prepare_base_line_for_taxes_computation(line, **values))
        Tax._add_tax_details_in_base_lines(base_lines, self.company_id)
        Tax._round_base_lines_tax_details(base_lines, self.company_id)
        return Tax._get_tax_totals_summary(base_lines, self.currency_id, self.company_id)

    @api.depends("line_ids.quantity", "line_ids.price_unit", "line_ids.tax_ids", "line_ids.date", "line_ids.product_id",
                 "partner_id")
    def _compute_amounts(self):
        for folio in self:
            if not folio.line_ids:
                folio.amount_untaxed = folio.amount_tax = folio.amount_total = 0.0
                continue
            totals = folio._tax_totals()
            folio.amount_untaxed = totals["base_amount_currency"]
            folio.amount_tax = totals["tax_amount_currency"]
            folio.amount_total = totals["total_amount_currency"]

    @api.depends("amount_total", "state", "payment_ids.state", "payment_ids.amount", "payment_ids.payment_type",
                 "payment_ids.move_id.line_ids.amount_residual", "invoice_id.amount_residual", "invoice_id.state")
    def _compute_balance(self):
        for folio in self:
            payments = folio.payment_ids.filtered(lambda p: p.state not in ("draft", "canceled", "rejected"))
            folio.amount_paid = sum(p.amount if p.payment_type == "inbound" else -p.amount for p in payments)
            invoice = folio.invoice_id
            if invoice.state == "posted":
                # What the invoice still needs, less folio payments not matched with it yet. This also sees
                # payments an accountant registers on the invoice itself.
                credit = sum(payments._hotel_receivable_lines().mapped("amount_residual"))
                folio.balance = invoice.amount_residual + credit
            else:
                folio.balance = folio.amount_total - folio.amount_paid

    # ------------------------------------------------------------------ buttons
    def _open_form(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.name, "res_model": "hotel.folio", "view_mode": "form",
                "res_id": self.id}

    def _check_open(self):
        for folio in self:
            if folio.state != "open":
                raise UserError(self.env._("%s is closed. Open a new folio for more charges.", folio.name))

    def action_take_payment(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.env._("Payment"), "res_model": "hotel.payment",
                "view_mode": "form", "target": "new",
                "context": {"default_folio_id": self.id, "default_kind": "refund" if self.balance < 0 else "payment",
                            "default_amount": abs(self.balance)}}

    def action_move_charges(self):
        self.ensure_one()
        self._check_open()
        return {"type": "ir.actions.act_window", "name": self.env._("Split or Move Charges"),
                "res_model": "hotel.folio.move", "view_mode": "form", "target": "new",
                "context": {"default_folio_id": self.id}}

    def action_view_invoice(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.env._("Invoice"), "res_model": "account.move",
                "view_mode": "form", "res_id": self.invoice_id.id}

    def action_print_invoice(self):
        self.ensure_one()
        return self.env.ref("account.account_invoices").sudo().report_action(self.invoice_id)

    def action_print(self):
        return self.env.ref("scidecs_hotel.report_folio").report_action(self)

    # ------------------------------------------------------------------ invoice and payments
    def _register_payment(self, amount, journal, kind="payment", reference=False, date=False):
        """Record money received or given back as a posted Odoo payment.

        Front desk staff have no accounting rights, so the payment is created with sudo after the checks here.
        """
        self.ensure_one()
        self.check_access("write")
        currency = self.currency_id
        if currency.compare_amounts(amount, 0) <= 0:
            raise UserError(self.env._("Enter an amount above zero."))
        if journal.company_id != self.company_id or journal.type not in ("cash", "bank", "credit"):
            raise UserError(self.env._("Choose a cash, bank or card journal of this property."))
        if kind == "refund" and currency.compare_amounts(amount, -self.balance) > 0:
            raise UserError(self.env._("Only %s can be given back on this folio.",
                                       formatLang(self.env, max(-self.balance, 0), currency_obj=currency)))
        direction = "inbound" if kind == "payment" else "outbound"
        payment = self.env["account.payment"].sudo().with_company(self.company_id).create({
            "payment_type": direction, "partner_type": "customer", "partner_id": self.partner_id.id,
            "amount": amount, "currency_id": currency.id, "journal_id": journal.id,
            "date": date or self.env["hotel.property"]._today(self.company_id),
            "memo": " ".join(filter(None, [self.name, reference])), "hotel_folio_id": self.id})
        if not payment.outstanding_account_id:
            payment.outstanding_account_id = payment._get_outstanding_account(direction)
        payment.action_post()
        self.message_post(body=self.env._(
            "%(what)s of %(amount)s recorded (%(journal)s).",
            what=self.env._("Payment") if kind == "payment" else self.env._("Refund"),
            amount=formatLang(self.env, amount, currency_obj=currency), journal=journal.name))
        self._reconcile()
        return payment

    def _reconcile(self):
        """Match the folio's payments and refunds with its invoice."""
        for folio in self.sudo():
            payments = folio.payment_ids.filtered(lambda p: p.state not in ("draft", "canceled", "rejected"))
            lines = payments._hotel_receivable_lines()
            if folio.invoice_id.state == "posted":
                lines |= folio.invoice_id.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")
            lines = lines.filtered(lambda l: not l.reconciled and l.parent_state == "posted")
            for account in lines.account_id:
                todo = lines.filtered(lambda l: l.account_id == account)
                if any(l.balance > 0 for l in todo) and any(l.balance < 0 for l in todo):
                    todo.reconcile()

    def _invoice_vals(self):
        self.ensure_one()
        lines = self.line_ids.sorted(lambda l: (l.date, l.id))
        vals = {
            "move_type": "out_invoice", "partner_id": self.partner_id.id, "company_id": self.company_id.id,
            "currency_id": self.currency_id.id, "invoice_origin": self.name, "hotel_folio_id": self.id,
            "invoice_date": self.env["hotel.property"]._today(self.company_id),
            # The taxes on the folio are the ones on the invoice; no mapping by customer address.
            "fiscal_position_id": False,
            "invoice_line_ids": [(0, 0, {
                "sequence": i, "product_id": line.product_id.id, "name": line.name, "quantity": line.quantity,
                "price_unit": line.price_unit, "discount": 0.0, "tax_ids": [(6, 0, line.tax_ids.ids)],
            }) for i, line in enumerate(lines, 1)]}
        Move = self.env["account.move"]
        if "invoice_cash_rounding_id" in Move._fields:
            vals["invoice_cash_rounding_id"] = False
        if self.tax_mode:
            vals["document_tax_mode"] = self.tax_mode
        prop = self.env["hotel.property"]._get(self.company_id)
        if prop.supply_at_hotel and prop.is_india and self.company_id.state_id:
            vals["l10n_in_state_id"] = self.company_id.state_id.id
        return vals

    def action_create_invoice(self):
        """Create and post the invoice, check it against the folio and match the payments."""
        self.check_access("write")
        for folio in self:
            folio._check_open()
            if not folio.line_ids:
                raise UserError(self.env._("%s has no charges to invoice.", folio.name))
            if folio.currency_id.compare_amounts(folio.amount_total, 0) < 0:
                raise UserError(self.env._("The total of %s is negative. Check its discounts.", folio.name))
            move = self.env["account.move"].sudo().with_company(folio.company_id).create(folio._invoice_vals())
            for ours, theirs in ((folio.amount_untaxed, move.amount_untaxed), (folio.amount_total, move.amount_total)):
                if folio.currency_id.compare_amounts(ours, theirs):
                    raise UserError(self.env._(
                        "The invoice comes to %(invoice)s but the folio to %(folio)s, so no invoice was made. "
                        "Check the taxes on the charges.",
                        invoice=formatLang(self.env, theirs, currency_obj=folio.currency_id),
                        folio=formatLang(self.env, ours, currency_obj=folio.currency_id)))
            move.action_post()
            folio.sudo().write({"invoice_id": move.id, "state": "invoiced"})
            folio._reconcile()
        return self.action_view_invoice() if len(self) == 1 else True

    def action_reopen(self):
        """After the accountant cancelled or fully credited the invoice: correct the folio and invoice it again."""
        if not self.env.su and not self.env.user.has_group("scidecs_hotel.group_hotel_manager"):
            raise AccessError(self.env._("Only hotel managers can reopen a folio."))
        for folio in self.sudo():
            invoice = folio.invoice_id
            if folio.state == "invoiced" and invoice.state != "cancel" and invoice.payment_state != "reversed":
                raise UserError(self.env._(
                    "Cancel invoice %s or credit it in full first.", invoice.name))
            folio.write({"state": "open", "invoice_id": False})

    def action_close(self):
        for folio in self:
            folio._check_open()
            if folio.line_ids or not folio.currency_id.is_zero(folio.balance):
                raise UserError(self.env._("Only a folio with no charges and no balance can be closed without an invoice."))
            folio.sudo().state = "closed"


class HotelFolioLine(models.Model):
    _name = "hotel.folio.line"
    _description = "Folio Charge"
    _order = "date, id"
    _check_company_auto = True

    folio_id = fields.Many2one("hotel.folio", required=True, ondelete="cascade", index=True, check_company=True)
    date = fields.Date(required=True, default=lambda self: self.env["hotel.property"]._today())
    kind = fields.Selection([("room", "Room"), ("extra", "Extra")], default="extra", required=True, readonly=True)
    product_id = fields.Many2one("product.product", string="Item", check_company=True,
                                 domain="[('sale_ok', '=', True), ('hotel_extra', '=', True)]")
    name = fields.Char(string="Description", required=True)
    quantity = fields.Float(default=1.0, required=True, digits=(16, 2))
    price_unit = fields.Monetary(string="Price")
    tax_ids = fields.Many2many("account.tax", string="Taxes", check_company=True,
                               domain="[('type_tax_use', '=', 'sale'), ('company_id', '=', company_id)]")
    price_subtotal = fields.Monetary(string="Before Tax", compute="_compute_subtotal", store=True)
    price_total = fields.Monetary(string="Amount", compute="_compute_subtotal", store=True)
    night_id = fields.Many2one("hotel.night", readonly=True, ondelete="restrict", copy=False)
    reservation_id = fields.Many2one("hotel.reservation", string="Booking", readonly=True, index=True)
    company_id = fields.Many2one(related="folio_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="folio_id.currency_id")
    state = fields.Selection(related="folio_id.state")

    compat.sql_constraints(locals(), (
        "night_uniq", "unique(night_id)", "This night is already charged."))

    @api.depends("quantity", "price_unit", "tax_ids", "product_id", "folio_id.tax_mode")
    def _compute_subtotal(self):
        for line in self:
            res = compat.compute_taxes(line.tax_ids, line.price_unit, line.currency_id or line.env.company.currency_id,
                                       line.quantity, line.product_id, line.folio_id.partner_id, line.folio_id.tax_mode)
            line.price_subtotal, line.price_total = res["total_excluded"], res["total_included"]

    @api.onchange("product_id")
    def _onchange_product_id(self):
        if self.product_id:
            company = self.folio_id.company_id or self.env.company
            self.name = self.product_id.display_name
            self.price_unit = self.product_id.with_company(company).lst_price
            self.tax_ids = self.product_id.taxes_id.filtered(lambda t: t.company_id == company)

    def _guard(self):
        """Only managers discount or touch a room charge."""
        if self.env.su or self.env.user.has_group("scidecs_hotel.group_hotel_manager"):
            return
        for line in self:
            if line.price_unit < 0 or line.quantity < 0:
                raise AccessError(self.env._("Only hotel managers can give a discount."))
            if line.kind == "room":
                raise AccessError(self.env._("Only hotel managers can change a room charge."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not self.env.su:
                vals["kind"] = "extra"
                vals.pop("night_id", None)
            if vals.get("product_id") and not vals.get("name"):
                vals["name"] = self.env["product.product"].browse(vals["product_id"]).display_name
        lines = super().create(vals_list)
        lines.folio_id._check_open()
        lines._guard()
        for line in lines.filtered(lambda l: not l.reservation_id and l.folio_id.reservation_id):
            line.reservation_id = line.folio_id.reservation_id
        return lines

    def write(self, vals):
        guarded = {"folio_id", "date", "product_id", "name", "quantity", "price_unit", "tax_ids", "kind", "night_id"}
        if guarded & set(vals):
            self.folio_id._check_open()
            self._guard()
            if not self.env.su:
                if {"kind", "night_id", "folio_id"} & set(vals):
                    raise AccessError(self.env._("Use Split or Move Charges to move a charge."))
                if {"price_unit", "quantity"} & set(vals) and any(line.night_id for line in self):
                    raise UserError(self.env._(
                        "To change the price of a night, remove its charge here and correct the price on the "
                        "booking's Nights tab. It is charged again at the end of the day or at check-out."))
        res = super().write(vals)
        if guarded & set(vals):
            self._guard()
        return res

    def unlink(self):
        self.folio_id._check_open()
        self._guard()
        for line in self:
            line.folio_id.message_post(body=self.env._(
                "Charge removed: %(name)s, %(amount)s.", name=line.name,
                amount=formatLang(self.env, line.price_total, currency_obj=line.currency_id)))
        # Through the ORM, so the nights are open for charging again.
        self.env["hotel.night"].sudo().search([("folio_line_id", "in", self.ids)]).write({"folio_line_id": False})
        return super().unlink()
