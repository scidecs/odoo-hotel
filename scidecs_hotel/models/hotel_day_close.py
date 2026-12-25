# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

from . import compat


class HotelDayClose(models.Model):
    """End of day. Running it again for the same day never charges a night twice."""
    _name = "hotel.day.close"
    _description = "End of Day"
    _order = "date desc"
    _rec_name = "date"

    date = fields.Date(string="Night Of", required=True, default=lambda self: self._default_date())
    company_id = fields.Many2one("res.company", string="Property", required=True, index=True, readonly=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    state = fields.Selection([("draft", "To Run"), ("done", "Done")], default="draft", string="Status", required=True, readonly=True)
    run_at = fields.Datetime(string="Last Run", readonly=True)
    run_by = fields.Many2one("res.users", string="Run By", readonly=True)
    charges_posted = fields.Integer(string="Room Charges Posted", readonly=True)
    pending_arrival_ids = fields.Many2many("hotel.reservation", compute="_compute_pending", string="Not Arrived")
    overdue_ids = fields.Many2many("hotel.reservation", compute="_compute_pending", string="Should Have Left")
    pending_charges = fields.Integer(compute="_compute_pending", string="Nights to Charge")
    mark_no_show = fields.Boolean(string="Mark Them as No-show", help="Releases their rooms.")
    rooms_total = fields.Integer(string="Rooms", readonly=True)
    rooms_blocked = fields.Integer(string="Out of Order", readonly=True)
    rooms_sold = fields.Integer(string="Rooms Sold", readonly=True)
    occupancy = fields.Float(string="Occupancy %", readonly=True, digits=(5, 1), **compat.aggregator("avg"))
    revenue = fields.Monetary(string="Room Revenue", readonly=True)
    adr = fields.Monetary(string="ADR", readonly=True, **compat.aggregator(None))
    revpar = fields.Monetary(string="RevPAR", readonly=True, **compat.aggregator(None))
    arrivals = fields.Integer(readonly=True)
    departures = fields.Integer(readonly=True)
    no_shows = fields.Integer(string="No-shows", readonly=True)

    compat.sql_constraints(locals(), (
        "date_company_uniq", "unique(date, company_id)", "This day already has an end-of-day record. Open it and run it again."))

    @api.model
    def _default_date(self):
        """Before noon people close the night before, later in the day the coming night."""
        now = self.env["hotel.property"]._get()._now()
        return now.date() - timedelta(days=1) if now.hour < 12 else now.date()

    @api.depends("date")
    def _compute_display_name(self):
        for close in self:
            close.display_name = self.env._("Night of %s", format_date(self.env, close.date, date_format="d MMM y")) \
                if close.date else self.env._("End of Day")

    def _due_nights(self):
        self.ensure_one()
        return self.env["hotel.night"].sudo().search([
            ("company_id", "=", self.company_id.id), ("date", "<=", self.date), ("reservation_id.state", "=", "checked_in"),
            ("posted", "=", False), ("released", "=", False)])

    def _not_arrived(self):
        self.ensure_one()
        return self.env["hotel.reservation"].search([
            ("company_id", "=", self.company_id.id), ("state", "=", "confirmed"), ("checkin_date", "<=", self.date)])

    @api.depends("date", "company_id", "state")
    def _compute_pending(self):
        for close in self:
            if not close.date:
                close.pending_arrival_ids = close.overdue_ids = False
                close.pending_charges = 0
                continue
            close.pending_arrival_ids = close._not_arrived()
            close.overdue_ids = self.env["hotel.reservation"].search([
                ("company_id", "=", close.company_id.id), ("state", "=", "checked_in"), ("checkout_date", "<=", close.date)])
            close.pending_charges = len(close._due_nights())

    @api.model
    def action_open_today(self):
        date = self._default_date()
        close = self.search([("company_id", "=", self.env.company.id), ("date", "=", date)], limit=1) \
            or self.create({"date": date})
        return {"type": "ir.actions.act_window", "name": self.env._("End of Day"), "res_model": "hotel.day.close",
                "view_mode": "form", "res_id": close.id}

    def write(self, vals):
        if "date" in vals and any(c.state == "done" for c in self):
            raise UserError(self.env._("The date of a finished day can't change."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_done(self):
        if any(close.state == "done" for close in self):
            raise UserError(self.env._("A finished day can't be deleted. Run it again to refresh its figures."))

    def action_run(self):
        compat.check_access(self, "write")
        self._run()

    def _run(self):
        for close in self:
            prop = self.env["hotel.property"]._get(close.company_id)
            if close.date > prop._now().date():
                raise UserError(self.env._("A day that has not come yet can't be closed."))
            if close.mark_no_show:
                close._not_arrived().action_no_show()
            posted = close._due_nights()._post_charges()
            if close.state != "done":
                # Rooms slept in need cleaning; only once, so a second run doesn't undo the cleaning.
                self.env["hotel.night"].sudo().search([
                    ("company_id", "=", close.company_id.id), ("date", "=", close.date), ("released", "=", False),
                    ("reservation_id.state", "=", "checked_in")]).room_id.write({"hk_state": "dirty"})
            stats = self.env["hotel.night"]._day_stats(close.company_id, close.date, close.date)[close.date]
            Reservation = self.env["hotel.reservation"]
            base = [("company_id", "=", close.company_id.id)]
            close.sudo().write({
                "state": "done", "run_at": fields.Datetime.now(), "run_by": self.env.uid, "mark_no_show": False,
                "charges_posted": close.charges_posted + len(posted), **stats,
                "arrivals": Reservation.search_count(
                    base + [("checkin_date", "=", close.date), ("state", "in", ("checked_in", "checked_out"))]),
                "departures": Reservation.search_count(
                    base + [("checkout_date", "=", close.date), ("state", "=", "checked_out")]),
                "no_shows": Reservation.search_count(
                    base + [("checkin_date", "=", close.date), ("state", "=", "no_show")])})


class HotelNight(models.Model):
    _inherit = "hotel.night"

    @api.model
    def _day_stats(self, company, date_from, date_to, room_type=None):
        """{day: figures} for each night, the one place where occupancy, ADR and RevPAR are worked out.

        Rooms available = rooms - out of order. Occupancy = sold / available. ADR = room revenue / sold.
        RevPAR = room revenue / available. Revenue is before tax. Past nights count guests who stayed;
        tonight and later nights also count confirmed bookings.
        """
        today = self.env["hotel.property"]._today(company)
        domain = [("company_id", "=", company.id)] + ([("room_type_id", "=", room_type.id)] if room_type else [])
        total = self.env["hotel.room"].sudo().search_count(domain)
        res = {}
        day = date_from
        while day <= date_to:
            res[day] = {"rooms_total": total, "rooms_blocked": 0, "rooms_sold": 0, "revenue": 0.0}
            day += timedelta(days=1)
        for night in self.sudo().search(domain + [("date", ">=", date_from), ("date", "<=", date_to)]):
            row, state = res[night.date], night.reservation_id.state
            if night.block_id:
                row["rooms_blocked"] += 1
            elif state in ("checked_in", "checked_out") or state == "confirmed" and night.date >= today:
                row["rooms_sold"] += 1
                row["revenue"] += night.price_untaxed
        for row in res.values():
            row.update(self._ratios(company, row["rooms_total"] - row["rooms_blocked"], row["rooms_sold"], row["revenue"]))
        return res

    @api.model
    def _ratios(self, company, available, sold, revenue):
        currency = company.currency_id
        return {"occupancy": 100.0 * sold / available if available else 0.0,
                "adr": currency.round(revenue / sold) if sold else 0.0,
                "revpar": currency.round(revenue / available) if available else 0.0}
