# -*- coding: utf-8 -*-
from datetime import timedelta
from itertools import groupby

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import formatLang

from . import compat

HOLDING = ("confirmed", "checked_in")
STAY_FIELDS = {"room_id", "room_type_id", "checkin_date", "checkout_date"}
PRICE_FIELDS = {"room_type_id", "rate_plan_id", "manual_price", "nightly_price", "adults", "children"}


class HotelReservation(models.Model):
    """A booking of one room. Rooms booked together share a ``hotel.group``."""
    _name = "hotel.reservation"
    _description = "Booking"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "checkin_date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="Booking No.", required=True, copy=False, readonly=True, default="New", index=True)
    guest_id = fields.Many2one("hotel.guest", string="Guest", required=True, tracking=True, index=True,
                               ondelete="restrict", check_company=True)
    guest_phone = fields.Char(related="guest_id.phone", string="Phone")
    group_id = fields.Many2one("hotel.group", string="Group", index=True, ondelete="restrict", check_company=True)
    checkin_date = fields.Date(string="Arrival", required=True, tracking=True, index=True,
                               default=lambda self: self.env["hotel.property"]._today())
    checkout_date = fields.Date(string="Departure", required=True, tracking=True, index=True,
                                default=lambda self: fields.Date.add(self.env["hotel.property"]._today(), days=1))
    nights = fields.Integer(compute="_compute_nights", store=True)
    room_type_id = fields.Many2one("hotel.room.type", string="Room Type", required=True, tracking=True,
                                   ondelete="restrict", check_company=True,
                                   help="The type the guest pays for. The room itself may be of another type.")
    room_id = fields.Many2one("hotel.room", string="Room", tracking=True, index=True, ondelete="restrict",
                              check_company=True, domain="[('id', 'in', free_room_ids)]")
    free_room_ids = fields.Many2many("hotel.room", compute="_compute_free_room_ids")
    adults = fields.Integer(default=2, required=True)
    children = fields.Integer(default=0)
    rate_plan_id = fields.Many2one("hotel.rate.plan", string="Rate Plan", check_company=True, tracking=True,
                                   default=lambda self: self.env["hotel.property"]._get().rate_plan_id)
    manual_price = fields.Boolean(string="Fixed Price", help="Charge the same agreed price every night.")
    nightly_price = fields.Monetary(string="Agreed Nightly Price", tracking=True)
    night_ids = fields.One2many("hotel.night", "reservation_id", string="Nightly Prices", copy=False)
    amount_room = fields.Monetary(string="Room Total", compute="_compute_amount_room", store=True,
                                  help="Sum of the nightly prices.")
    price_summary = fields.Char(compute="_compute_price_summary", string="Price")
    source = fields.Selection(
        [("walk_in", "Walk-in"), ("phone", "Phone"), ("email", "Email"), ("website", "Own website"),
         ("agent", "Travel agent"), ("company", "Company"), ("other", "Other")], default="walk_in", string="Booked Through")
    source_ref = fields.Char(string="Their Reference")
    note = fields.Text(string="Requests and Notes")
    state = fields.Selection(
        [("confirmed", "Confirmed"), ("checked_in", "In house"), ("checked_out", "Checked out"),
         ("cancelled", "Cancelled"), ("no_show", "No-show")],
        default="confirmed", string="Status", required=True, readonly=True, tracking=True, copy=False, index=True)
    actual_checkin = fields.Datetime(string="Checked In At", readonly=True, copy=False)
    actual_checkout = fields.Datetime(string="Checked Out At", readonly=True, copy=False)
    folio_ids = fields.One2many("hotel.folio", "reservation_id", string="Folios", copy=False)
    balance = fields.Monetary(compute="_compute_balance", string="Balance Due")
    room_status = fields.Selection(related="room_id.hk_state", string="Room Status")
    is_late = fields.Boolean(compute="_compute_is_late", string="Overdue")
    company_id = fields.Many2one("res.company", string="Property", required=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")

    # ------------------------------------------------------------------ computes
    @api.depends("name", "guest_id", "room_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = " - ".join(filter(None, [rec.name, rec.guest_id.name, rec.room_id.name]))

    @api.depends("checkin_date", "checkout_date")
    def _compute_nights(self):
        for rec in self:
            rec.nights = max((rec.checkout_date - rec.checkin_date).days, 0) \
                if rec.checkin_date and rec.checkout_date else 0

    @api.depends("checkin_date", "checkout_date", "company_id")
    def _compute_free_room_ids(self):
        for rec in self:
            rec.free_room_ids = self.env["hotel.room"]._free_rooms(
                rec.company_id, rec.checkin_date, rec.checkout_date, ignore=rec._origin)

    @api.depends("night_ids.price")
    def _compute_amount_room(self):
        for rec in self:
            rec.amount_room = sum(rec.night_ids.mapped("price"))

    @api.depends("checkin_date", "checkout_date", "room_type_id", "rate_plan_id", "manual_price", "nightly_price",
                 "adults", "children", "night_ids.price")
    def _compute_price_summary(self):
        for rec in self:
            prices = rec.night_ids.sorted("date").mapped("price") if rec._origin and not rec._price_changed() \
                else [rec._night_price(day) for day in rec._stay_days()]
            rec.price_summary = rec._summarise(prices)

    def _price_changed(self):
        old = self._origin
        return any(self[f] != old[f] for f in ("checkin_date", "checkout_date", "manual_price", "nightly_price", "adults", "children")) \
            or any(self[f].ids != old[f].ids for f in ("room_type_id", "rate_plan_id"))

    def _summarise(self, prices):
        if not prices:
            return False
        money = lambda amount: formatLang(self.env, amount, currency_obj=self.currency_id or self.env.company.currency_id)
        parts = ["%s \u00d7 %s" % (len(list(run)), money(price)) for price, run in groupby(prices)]
        return "%s = %s" % (" + ".join(parts), money(sum(prices)))

    @api.depends("folio_ids.balance", "group_id.folio_id.balance", "group_id.single_bill")
    def _compute_balance(self):
        for rec in self:
            rec.balance = sum(rec.folio_ids.mapped("balance"))

    @api.depends("state", "checkin_date", "checkout_date")
    def _compute_is_late(self):
        for rec in self:
            today = self.env["hotel.property"]._today(rec.company_id) if rec.company_id else False
            rec.is_late = bool(today and (rec.state == "confirmed" and rec.checkin_date and rec.checkin_date < today
                                          or rec.state == "checked_in" and rec.checkout_date and rec.checkout_date < today))

    @api.onchange("room_id")
    def _onchange_room_id(self):
        if self.room_id and not self.room_type_id:
            self.room_type_id = self.room_id.room_type_id

    @api.onchange("checkin_date")
    def _onchange_checkin_date(self):
        if self.checkin_date and self.checkout_date and self.checkout_date <= self.checkin_date:
            self.checkout_date = self.checkin_date + timedelta(days=1)

    @api.onchange("checkin_date", "checkout_date")
    def _onchange_dates(self):
        if self.room_id and self.room_id not in self.free_room_ids:
            room, self.room_id = self.room_id, False
            return {"warning": {"title": self.env._("Room not free"), "message": self.env._(
                "Room %s is taken on these dates. Choose another one.", room.name)}}

    # ------------------------------------------------------------------ checks
    @api.constrains("checkin_date", "checkout_date")
    def _check_dates(self):
        for rec in self:
            if rec.checkout_date <= rec.checkin_date:
                raise ValidationError(self.env._("The departure must be after the arrival."))
            if (rec.checkout_date - rec.checkin_date).days > 730:
                raise ValidationError(self.env._("A booking can't be longer than two years."))

    @api.constrains("adults", "children", "room_type_id")
    def _check_guests(self):
        for rec in self:
            if rec.adults < 1 or rec.children < 0:
                raise ValidationError(self.env._("A booking needs at least one adult."))
            if rec.adults + rec.children > rec.room_type_id.max_occupancy:
                raise ValidationError(self.env._(
                    "%(type)s takes at most %(max)s guests.", type=rec.room_type_id.name,
                    max=rec.room_type_id.max_occupancy))

    @api.constrains("nightly_price")
    def _check_price(self):
        if any(rec.nightly_price < 0 for rec in self):
            raise ValidationError(self.env._("Prices can't be negative."))

    def _is_manager(self):
        return self.env.su or self.env.user.has_group("scidecs_hotel.group_hotel_manager")

    def _check_allowed(self, vals):
        if self._is_manager():
            return
        for rec in self:
            if (vals.get("manual_price") or "nightly_price" in vals and rec.manual_price) \
                    and self.env["hotel.property"]._get(rec.company_id).price_manager_only:
                raise AccessError(self.env._("Only hotel managers can set a price. Choose a rate plan."))
            if "guest_id" in vals and rec.guest_id.do_not_rent:
                raise UserError(self.env._(
                    "%s is marked Do Not Rent. Ask a hotel manager.", rec.guest_id.name))

    # ------------------------------------------------------------------ create / write
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.pop("state", None)
            if vals.get("room_id") and not vals.get("room_type_id"):
                vals["room_type_id"] = self.env["hotel.room"].browse(vals["room_id"]).room_type_id.id
            if vals.get("name", "New") == "New":
                company = self.env["res.company"].browse(vals.get("company_id") or self.env.company.id)
                vals["name"] = self.env["ir.sequence"].with_company(company).next_by_code("hotel.reservation") or "New"
        records = super().create(vals_list)
        for rec, vals in zip(records, vals_list):
            rec._check_allowed(vals)
        records._sync_nights()
        return records

    def write(self, vals):
        if "state" in vals and not self.env.context.get("hotel_stay_step"):
            raise UserError(self.env._("Use the buttons to check in, check out or cancel a booking."))
        if (STAY_FIELDS | PRICE_FIELDS | {"company_id"}) & set(vals) and not self.env.context.get("hotel_stay_step"):
            for rec in self:
                if rec.state not in HOLDING:
                    raise UserError(self.env._("%s is closed. Its dates, room and price can't be changed.", rec.name))
                if rec.state == "checked_in" and {"checkin_date", "company_id", "room_type_id"} & set(vals):
                    raise UserError(self.env._(
                        "The guest is already in house. Use Move Room or Change Departure."))
        res = super().write(vals)
        self._check_allowed(vals)
        if (STAY_FIELDS | PRICE_FIELDS) & set(vals) and not self.env.context.get("hotel_no_sync"):
            self._sync_nights(reprice=bool(PRICE_FIELDS & set(vals)))
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        for rec in self:
            if rec.state not in ("cancelled", "no_show") or rec.folio_ids:
                raise UserError(self.env._(
                    "Cancel %s instead of deleting it. Only cancelled bookings without a folio can be deleted.", rec.name))

    def copy(self, default=None):
        # A copy would claim the same room on the same dates.
        return super().copy(dict({"room_id": False}, **(default or {})))

    # ------------------------------------------------------------------ nights and prices
    def _stay_days(self):
        self.ensure_one()
        if not self.checkin_date or not self.checkout_date:
            return []
        count = (self.checkout_date - self.checkin_date).days
        return [self.checkin_date + timedelta(days=i) for i in range(max(0, min(count, 731)))]

    def _night_price(self, day):
        self.ensure_one()
        if self.manual_price:
            return self.nightly_price
        if not self.room_type_id:
            return 0.0
        return self.rate_plan_id._night_price(self.room_type_id, day, self.adults, self.children)

    def _sync_nights(self, reprice=False):
        """Bring the nights in line with the dates, the room and the price of each booking.

        Nights already charged keep their price; nights already slept keep their room.
        """
        Night = self.env["hotel.night"].sudo()
        for rec in self.filtered(lambda r: r.state in HOLDING):
            nights = rec.sudo().night_ids
            (rec.room_type_id | rec.room_id.room_type_id | nights.room_type_id)._lock()
            days = rec._stay_days()
            drop = nights.filtered(lambda n: n.date not in days)
            if drop.filtered("posted"):
                raise UserError(self.env._(
                    "The night of %s is already on the folio. Remove the charge first.",
                    drop.filtered("posted")[0].date.strftime("%d %b %Y")))
            drop.unlink()
            nights -= drop
            today = self.env["hotel.property"]._today(rec.company_id)
            fixed_before = today if rec.state == "checked_in" else rec.checkin_date
            known = {n.date: n for n in nights}
            occupied_type = rec.room_id.room_type_id or rec.room_type_id
            if rec.room_id:
                moving = [d for d in days if d >= fixed_before or d not in known]
                if moving:
                    Night._check_room_free(rec.room_id, min(moving), rec.checkout_date, rec)
            to_create = []

            def apply(rec=rec, known=known, days=days, to_create=to_create):
                for day in days:
                    night = known.get(day)
                    vals = {}
                    if not night or day >= fixed_before:
                        vals.update(room_id=rec.room_id.id, room_type_id=occupied_type.id, released=False)
                    if not night or reprice and not night.posted and not (night.price_manual and not rec.manual_price):
                        vals.update(price=rec._night_price(day), price_manual=False)
                    if night and vals:
                        night.write(vals)
                    elif not night:
                        to_create.append(dict(vals, date=day, reservation_id=rec.id, company_id=rec.company_id.id))
                Night.create(to_create)

            Night._guarded(apply)
            rec.invalidate_recordset(["night_ids"])
            rec.sudo().night_ids.filtered(lambda n: not n.posted)._set_untaxed()
            (occupied_type | rec.room_type_id)._check_capacity(rec.checkin_date, rec.checkout_date)

    def _set_state(self, state, **vals):
        self.with_context(hotel_stay_step=True, hotel_no_sync=True).write(dict(vals, state=state))

    # ------------------------------------------------------------------ front desk steps
    def action_check_in(self):
        for rec in self:
            prop = self.env["hotel.property"]._get(rec.company_id)
            today = prop._now().date()
            if rec.state != "confirmed":
                raise UserError(self.env._("%s can't be checked in: it is not a confirmed booking.", rec.name))
            if rec.checkin_date > today:
                raise UserError(self.env._(
                    "%(guest)s arrives on %(day)s. Change the arrival date first to check in early.",
                    guest=rec.guest_id.name, day=rec.checkin_date.strftime("%d %b %Y")))
            if rec.checkout_date <= today and not self.env.context.get("hotel_demo"):
                raise UserError(self.env._("This booking ended on %s. Change its departure date first.",
                                           rec.checkout_date.strftime("%d %b %Y")))
            if prop.require_id and not (rec.guest_id.id_type and rec.guest_id.id_number):
                raise UserError(self.env._("Fill in the ID type and number of %s first.", rec.guest_id.name))
            if not rec.room_id:
                rooms = self.env["hotel.room"]._free_rooms(
                    rec.company_id, rec.checkin_date, rec.checkout_date, rec.room_type_id, rec)
                ready = rooms.filtered(lambda r: r.hk_state in ("clean", "inspected"))
                if not rooms:
                    raise UserError(self.env._(
                        "No single %s room is free for the whole stay. Assign a room of another type, or move a booking.",
                        rec.room_type_id.name))
                rec.room_id = (ready or rooms)[0]
            if prop.clean_only and rec.room_id.hk_state in ("dirty", "cleaning"):
                raise UserError(self.env._("Room %s is not clean yet.", rec.room_id.name))
            inside = self.search([("room_id", "=", rec.room_id.id), ("state", "=", "checked_in")], limit=1)
            if inside:
                raise UserError(self.env._(
                    "%(guest)s is still in room %(room)s. Check them out or choose another room.",
                    guest=inside.guest_id.name, room=rec.room_id.name))
            rec._set_state("checked_in", actual_checkin=fields.Datetime.now())
            rec._get_folio()

    def _post_due_nights(self):
        """Charge every night up to last night, and the first night in any case."""
        for rec in self.filtered(lambda r: r.state == "checked_in"):
            today = self.env["hotel.property"]._today(rec.company_id)
            rec.sudo().night_ids.filtered(lambda n: n.date < today or n.date == rec.checkin_date)._post_charges()

    def _check_out(self):
        for rec in self:
            if rec.state != "checked_in":
                raise UserError(self.env._("%s is not in house.", rec.name))
            today = self.env["hotel.property"]._today(rec.company_id)
            rec._post_due_nights()
            left = rec.sudo().night_ids.filtered(lambda n: n.date >= today)
            # A night that is already charged stays charged, but the room is free again.
            left.filtered("posted").write({"released": True})
            left.filtered(lambda n: not n.posted).unlink()
            nights = rec.sudo().night_ids
            rec._set_state("checked_out", actual_checkout=fields.Datetime.now(),
                           checkout_date=max(nights.mapped("date")) + timedelta(days=1))
            rec.room_id.sudo().write({"hk_state": "dirty"})

    def action_check_out(self):
        """Post what is due, then show the bill."""
        self.ensure_one()
        if self.state != "checked_in":
            raise UserError(self.env._("%s is not in house.", self.name))
        self._post_due_nights()
        return self._wizard("hotel.checkout", self.env._("Check Out"))

    def _release(self, state):
        for rec in self:
            if rec.state != "confirmed":
                raise UserError(self.env._("Only a confirmed booking can be cancelled or marked as no-show. "
                                           "Check out a guest who is in house."))
            rec.sudo().night_ids.write({"released": True})
            rec._set_state(state)

    def action_cancel(self):
        self._release("cancelled")

    def action_no_show(self):
        for rec in self:
            if rec.checkin_date > self.env["hotel.property"]._today(rec.company_id):
                raise UserError(self.env._("%s has not been due yet.", rec.name))
        self._release("no_show")

    def action_reinstate(self):
        for rec in self:
            if rec.state not in ("cancelled", "no_show"):
                raise UserError(self.env._("Only cancelled and no-show bookings can be brought back."))
            rec._set_state("confirmed")
            rec._sync_nights()

    def _wizard(self, model, name, **defaults):
        self.ensure_one()
        context = {"default_reservation_id": self.id}
        context.update({"default_%s" % k: v for k, v in defaults.items()})
        return {"type": "ir.actions.act_window", "name": name, "res_model": model, "view_mode": "form",
                "target": "new", "context": context}

    def action_move_room(self):
        return self._wizard("hotel.stay.change", self.env._("Move Room"), kind="room")

    def action_change_departure(self):
        return self._wizard("hotel.stay.change", self.env._("Change Departure"), kind="dates")

    # ------------------------------------------------------------------ folio
    def _get_folio(self):
        """The open folio that takes this booking's room charges, created when needed."""
        self.ensure_one()
        if self.group_id.single_bill:
            return self.group_id._get_folio()
        folio = self.sudo().folio_ids.filtered(lambda f: f.state == "open" and f.is_main)[:1]
        return folio or self.env["hotel.folio"].sudo().with_company(self.company_id).create({
            "reservation_id": self.id, "guest_id": self.guest_id.id, "company_id": self.company_id.id,
            "partner_id": self.guest_id.partner_id.id, "is_main": True})

    def action_open_folio(self):
        self.ensure_one()
        folios = self.folio_ids | (self.group_id.folio_id if self.group_id.single_bill else self.env["hotel.folio"])
        if len(folios) > 1:
            return {"type": "ir.actions.act_window", "name": self.env._("Folios"), "res_model": "hotel.folio",
                    "view_mode": "list,form", "domain": [("id", "in", folios.ids)]}
        return (folios or self._get_folio())._open_form()

    def action_take_payment(self):
        self.ensure_one()
        return self._get_folio().with_env(self.env).action_take_payment()

    def action_print_card(self):
        return self.env.ref("scidecs_hotel.report_registration_card").report_action(self)
