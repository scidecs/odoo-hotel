# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from . import compat

HK_FIELDS = {"hk_state", "hk_note", "hk_user_id"}


class HotelAmenity(models.Model):
    _name = "hotel.amenity"
    _description = "Room Amenity"
    _order = "name"

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)


class HotelFloor(models.Model):
    _name = "hotel.floor"
    _description = "Floor"
    _order = "sequence, name"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one("res.company", string="Property", required=True, index=True,
                                 default=lambda self: self.env.company)


class HotelRoomType(models.Model):
    _name = "hotel.room.type"
    _description = "Room Type"
    _order = "sequence, name"
    _check_company_auto = True

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    base_occupancy = fields.Integer(string="Guests Included", default=2, required=True,
                                    help="Guests covered by the nightly price. Extra guests are charged on top.")
    max_occupancy = fields.Integer(string="Maximum Guests", default=3, required=True)
    price = fields.Monetary(string="Nightly Price", help="Used when no rate plan price applies to a night.")
    extra_adult = fields.Monetary(string="Extra Adult / Night")
    extra_child = fields.Monetary(string="Extra Child / Night")
    tax_ids = fields.Many2many(
        "account.tax", string="Taxes", check_company=True,
        domain="[('type_tax_use', '=', 'sale'), ('company_id', '=', company_id)]",
        default=lambda self: self.env.company.sudo().account_sale_tax_id,
        help="Taxes on room charges. If tax bands are set up, the band that fits the nightly price comes first.")
    product_id = fields.Many2one("product.product", string="Room Charge Product", check_company=True,
                                 domain="[('type', '=', 'service')]",
                                 help="Leave empty to use the product in the property settings.")
    amenity_ids = fields.Many2many("hotel.amenity", string="Amenities")
    room_ids = fields.One2many("hotel.room", "room_type_id", string="Rooms")
    room_count = fields.Integer(compute="_compute_room_count")
    company_id = fields.Many2one("res.company", string="Property", required=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    # Raised by every booking of this type, so two bookings at the same moment can't both take the last room.
    booking_seq = fields.Integer(readonly=True, copy=False, default=0)

    compat.sql_constraints(
        locals(),
        ("name_company_uniq", "unique(name, company_id)", "This property already has a room type with this name."),
        ("occupancy", "check(base_occupancy > 0 and max_occupancy >= base_occupancy)",
         "The maximum number of guests can't be lower than the guests included."),
        ("price_positive", "check(price >= 0 and extra_adult >= 0 and extra_child >= 0)", "Prices can't be negative."))

    @api.depends("room_ids")
    def _compute_room_count(self):
        for rec in self:
            rec.room_count = len(rec.room_ids)

    def _lock(self):
        """Make simultaneous bookings of the same room type wait for each other.

        An update (not only a lock) is needed: the second transaction then fails to serialise, Odoo repeats it
        automatically and it sees the first booking.
        """
        if self.ids:
            for type_id in sorted(self.ids):
                self.env.cr.execute(
                    "UPDATE hotel_room_type SET booking_seq = COALESCE(booking_seq, 0) + 1 WHERE id = %s", (type_id,))
            self.invalidate_recordset(["booking_seq"])

    def _check_capacity(self, date_from, date_to):
        """Never more bookings than rooms, counting bookings that have no room number yet."""
        Night, Room = self.env["hotel.night"].sudo(), self.env["hotel.room"].sudo()
        self.env.flush_all()
        for room_type in self:
            rooms = Room.search_count([("room_type_id", "=", room_type.id)])
            for day, taken in Night._read_group(
                    [("room_type_id", "=", room_type.id), ("released", "=", False),
                     ("date", ">=", date_from), ("date", "<", date_to)], ["date:day"], ["__count"], order="date:day"):
                if taken > rooms:
                    raise ValidationError(self.env._(
                        "%(type)s is full on the night of %(day)s: all %(rooms)s rooms are booked or out of order.",
                        type=room_type.display_name, rooms=rooms, day=fields.Date.to_date(day).strftime("%d %b %Y")))

    def _room_taxes(self, price):
        self.ensure_one()
        band = self.env["hotel.tax.band"].sudo().search([
            ("company_id", "=", self.company_id.id), ("price_from", "<=", price),
            "|", ("price_to", "=", 0), ("price_to", ">=", price)], order="price_from desc", limit=1)
        return band.tax_ids if band else self.sudo().tax_ids

    def _room_product(self):
        self.ensure_one()
        return self.sudo().product_id or self.env["hotel.property"]._get(self.company_id).room_product_id


class HotelTaxBand(models.Model):
    _name = "hotel.tax.band"
    _description = "Room Tax Band"
    _order = "company_id, price_from"
    _check_company_auto = True

    price_from = fields.Monetary(string="Nightly Price From", required=True)
    price_to = fields.Monetary(string="Up To", help="0 means no upper limit.")
    tax_ids = fields.Many2many("account.tax", string="Taxes", check_company=True,
                               domain="[('type_tax_use', '=', 'sale'), ('company_id', '=', company_id)]")
    company_id = fields.Many2one("res.company", string="Property", required=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")

    @api.constrains("price_from", "price_to", "company_id")
    def _check_overlap(self):
        for band in self:
            if band.price_from < 0 or band.price_to and band.price_to < band.price_from:
                raise ValidationError(self.env._("The upper price of a tax band must be higher than the lower price."))
            for other in self.search([("company_id", "=", band.company_id.id), ("id", "!=", band.id)]):
                if (not other.price_to or band.price_from <= other.price_to) \
                        and (not band.price_to or other.price_from <= band.price_to):
                    raise ValidationError(self.env._("Two tax bands cover the same nightly price."))

    @api.depends("price_from", "price_to")
    def _compute_display_name(self):
        for band in self:
            band.display_name = "%s - %s" % (band.price_from, band.price_to or "...")


class HotelRoom(models.Model):
    _name = "hotel.room"
    _description = "Room"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "sequence, name"
    _check_company_auto = True

    name = fields.Char(string="Room No.", required=True)
    sequence = fields.Integer(default=10)
    room_type_id = fields.Many2one("hotel.room.type", string="Room Type", required=True, index=True,
                                   ondelete="restrict", check_company=True)
    floor_id = fields.Many2one("hotel.floor", string="Floor", check_company=True, ondelete="restrict")
    amenity_ids = fields.Many2many("hotel.amenity", string="Extra Amenities",
                                   help="Only what this room has on top of its room type.")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", string="Property", required=True, index=True,
                                 default=lambda self: self.env.company)
    hk_state = fields.Selection(
        [("dirty", "Dirty"), ("cleaning", "Cleaning"), ("clean", "Clean"), ("inspected", "Inspected")],
        string="Housekeeping", default="clean", required=True, tracking=True, group_expand="_expand_hk_state")
    hk_user_id = fields.Many2one("res.users", string="Cleaner", check_company=True,
                                 domain="[('share', '=', False)]")
    hk_note = fields.Char(string="Housekeeping Note")
    occupancy = fields.Selection(
        [("vacant", "Vacant"), ("arriving", "Arriving today"), ("occupied", "Occupied"),
         ("departing", "Leaving today"), ("blocked", "Out of order")],
        compute="_compute_occupancy", compute_sudo=True, string="Today")
    block_ids = fields.One2many("hotel.room.block", "room_id", string="Out-of-order Periods")

    compat.sql_constraints(locals(), (
        "name_company_uniq", "unique(name, company_id)", "This property already has a room with this number."))

    @api.model
    def _expand_hk_state(self, *args):
        return [key for key, _label in self._fields["hk_state"].selection]

    def _compute_occupancy(self):
        """Status only, no guest details, so housekeeping can see it."""
        for company in self.company_id:
            rooms = self.filtered(lambda r: r.company_id == company)
            today = self.env["hotel.property"]._today(company)
            stays = self.env["hotel.reservation"].search([
                ("room_id", "in", rooms.ids), ("state", "in", ("confirmed", "checked_in")),
                ("checkin_date", "<=", today)])
            blocked = self.env["hotel.night"].search([
                ("room_id", "in", rooms.ids), ("block_id", "!=", False), ("date", "=", today)]).room_id
            for room in rooms:
                mine = stays.filtered(lambda s: s.room_id == room)
                inside = mine.filtered(lambda s: s.state == "checked_in")
                if inside:
                    room.occupancy = "departing" if min(inside.mapped("checkout_date")) <= today else "occupied"
                elif room in blocked:
                    room.occupancy = "blocked"
                else:
                    room.occupancy = "arriving" if mine else "vacant"
        self.filtered(lambda r: not r.company_id).occupancy = "vacant"

    def write(self, vals):
        if not self.env.su and set(vals) - HK_FIELDS and not self.env.user.has_group("scidecs_hotel.group_hotel_manager"):
            raise AccessError(self.env._("Only hotel managers can change a room. You can update its housekeeping status."))
        if "room_type_id" in vals or "company_id" in vals or vals.get("active") is False:
            changed = self.filtered(lambda r: vals.get("active") is False
                                    or r.room_type_id.id != vals.get("room_type_id", r.room_type_id.id)
                                    or r.company_id.id != vals.get("company_id", r.company_id.id))
            changed._check_no_future_nights()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        if self.env["hotel.night"].sudo().search_count([("room_id", "in", self.ids)], limit=1):
            raise UserError(self.env._("This room has bookings. Archive it instead of deleting it."))

    def _check_no_future_nights(self):
        for room in self:
            today = self.env["hotel.property"]._today(room.company_id)
            night = self.env["hotel.night"].sudo().search([
                ("room_id", "=", room.id), ("released", "=", False), ("date", ">=", today)], limit=1)
            if night:
                raise UserError(self.env._(
                    "Room %(room)s is still in use by %(what)s. Move that first.", room=room.name,
                    what=night.reservation_id.name or self.env._("an out-of-order period")))
            room.room_type_id._lock()

    @api.model
    def _free_rooms(self, company, date_from, date_to, room_type=None, ignore=None):
        """Rooms with no booking and no out-of-order night from ``date_from`` to ``date_to`` (departure day)."""
        domain = [("company_id", "=", company.id)]
        if room_type:
            domain.append(("room_type_id", "=", room_type.id))
        rooms = self.search(domain)
        if not date_from or not date_to or date_to <= date_from:
            return self.browse()
        busy = [("room_id", "in", rooms.ids), ("released", "=", False), ("date", ">=", date_from), ("date", "<", date_to)]
        if ignore and ignore.ids:
            busy += ["|", ("reservation_id", "=", False), ("reservation_id", "not in", ignore.ids)]
        return rooms - self.env["hotel.night"].sudo().search(busy).room_id.with_env(self.env)

    def action_hk_next(self):
        """One tap: dirty, cleaning, clean. A clean room becomes inspected."""
        steps = {"dirty": "cleaning", "cleaning": "clean", "clean": "inspected", "inspected": "dirty"}
        for room in self:
            room.hk_state = steps[room.hk_state]

    def action_mark_dirty(self):
        self.write({"hk_state": "dirty"})

    def action_mark_clean(self):
        self.write({"hk_state": "clean"})


class HotelRoomBlock(models.Model):
    _name = "hotel.room.block"
    _description = "Out-of-order Period"
    _order = "date_from desc, id desc"
    _rec_name = "reason"
    _check_company_auto = True

    room_id = fields.Many2one("hotel.room", string="Room", required=True, index=True, ondelete="cascade",
                              check_company=True)
    reason = fields.Char(required=True)
    date_from = fields.Date(string="First Night", required=True,
                            default=lambda self: self.env["hotel.property"]._today())
    date_to = fields.Date(string="Last Night", required=True,
                          default=lambda self: self.env["hotel.property"]._today())
    company_id = fields.Many2one(related="room_id.company_id", store=True, index=True)
    night_ids = fields.One2many("hotel.night", "block_id")

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for block in self:
            if block.date_to < block.date_from:
                raise ValidationError(self.env._("The last night can't be before the first night."))
            if (block.date_to - block.date_from).days > 730:
                raise ValidationError(self.env._("An out-of-order period can't be longer than two years. "
                                                 "Archive the room instead."))

    @api.model_create_multi
    def create(self, vals_list):
        blocks = super().create(vals_list)
        blocks._sync_nights()
        return blocks

    def write(self, vals):
        res = super().write(vals)
        if {"room_id", "date_from", "date_to"} & set(vals):
            self._sync_nights()
        return res

    def _sync_nights(self):
        Night = self.env["hotel.night"].sudo()
        for block in self:
            block.sudo().night_ids.unlink()
            room = block.room_id
            room.room_type_id._lock()
            end = block.date_to + timedelta(days=1)
            Night._check_room_free(room, block.date_from, end)
            Night._create_guarded([{
                "block_id": block.id, "room_id": room.id, "room_type_id": room.room_type_id.id,
                "company_id": room.company_id.id, "date": block.date_from + timedelta(days=i),
            } for i in range((end - block.date_from).days)])
            room.room_type_id._check_capacity(block.date_from, end)

    def action_back_in_service(self):
        """The room is ready again: free it from tonight on."""
        for block in self:
            yesterday = self.env["hotel.property"]._today(block.company_id) - timedelta(days=1)
            if block.date_from > yesterday:
                block.unlink()
            elif block.date_to > yesterday:
                block.date_to = yesterday
        return {"type": "ir.actions.client", "tag": "soft_reload"}
