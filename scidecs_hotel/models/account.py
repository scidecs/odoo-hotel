# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    hotel_folio_id = fields.Many2one("hotel.folio", string="Hotel Folio", readonly=True, copy=False, index="btree_not_null",
                                     groups="scidecs_hotel.group_hotel_frontdesk,account.group_account_invoice")


class AccountPayment(models.Model):
    _inherit = "account.payment"

    hotel_folio_id = fields.Many2one("hotel.folio", string="Hotel Folio", readonly=True, copy=False, index="btree_not_null",
                                     groups="scidecs_hotel.group_hotel_frontdesk,account.group_account_invoice")

    def _hotel_receivable_lines(self):
        return self.sudo().move_id.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")


class ProductTemplate(models.Model):
    _inherit = "product.template"

    hotel_extra = fields.Boolean(string="Hotel Extra", help="Can be added to a guest folio, for example laundry or an airport transfer.")
