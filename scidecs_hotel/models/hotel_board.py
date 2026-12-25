# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models

from . import compat


class HotelBoard(models.AbstractModel):
    """Data for the room board, the first screen of the app."""
    _name = "hotel.board"
    _description = "Room Board"

    @api.model
    def _kinds(self):
        today = self.env["hotel.property"]._today()
        base = [("company_id", "=", self.env.company.id)]
        return {
            "arrivals": base + [("state", "=", "confirmed"), ("checkin_date", "<=", today)],
            "departures": base + [("state", "=", "checked_in"), ("checkout_date", "<=", today)],
            "in_house": base + [("state", "=", "checked_in")],
        }

    @api.model
    def get_data(self, start=False, days=14):
        compat.check_access(self.env["hotel.reservation"], "read")
        company = self.env.company
        today = self.env["hotel.property"]._today()
        days = max(7, min(int(days), 31))
        start = fields.Date.to_date(start) or today - timedelta(days=1)
        end = start + timedelta(days=days)
        dates = [start + timedelta(days=i) for i in range(days)]
        rooms = self.env["hotel.room"].search([("company_id", "=", company.id)])
        nights = self.env["hotel.night"].search([
            ("company_id", "=", company.id), ("released", "=", False), ("date", ">=", start), ("date", "<", end)],
            order="date, id")

        # Consecutive nights of one booking in one room are one bar.
        bars, latest = [], {}
        for night in nights:
            key = (night.reservation_id.id, night.block_id.id, night.room_id.id)
            index = (night.date - start).days
            bar = latest.get(key)
            if bar and bar["start"] + bar["span"] == index:
                bar["span"] += 1
                continue
            bar = latest[key] = self._bar(night, index, start, today)
            bars.append(bar)
        by_room, waiting = {}, {}
        for bar in bars:
            if bar["room_id"]:
                by_room.setdefault(bar["room_id"], []).append(bar)
            else:
                waiting.setdefault(bar["type_id"], []).append(bar)

        types = []
        for room_type in rooms.room_type_id.sorted(lambda t: (t.sequence, t.name)):
            mine = rooms.filtered(lambda r: r.room_type_id == room_type)
            taken = [0] * days
            for night in nights:
                if night.room_type_id == room_type:
                    taken[(night.date - start).days] += 1
            types.append({
                "id": room_type.id, "name": room_type.name, "free": [len(mine) - n for n in taken],
                "waiting": self._lanes(waiting.get(room_type.id, [])),
                "rooms": [{"id": r.id, "name": r.name, "floor": r.floor_id.name or "", "hk": r.hk_state,
                           "bars": by_room.get(r.id, [])} for r in mine]})
        Reservation = self.env["hotel.reservation"]
        free_tonight = self.env["hotel.room"]._free_rooms(company, today, today + timedelta(days=1))
        return {
            "start": fields.Date.to_string(start), "today": fields.Date.to_string(today),
            "days": [{"date": fields.Date.to_string(d), "dow": d.strftime("%a"), "day": d.day,
                      "month": d.strftime("%b"), "today": d == today, "weekend": d.weekday() >= 5} for d in dates],
            "types": types,
            "stats": dict({kind: Reservation.search_count(domain) for kind, domain in self._kinds().items()},
                          free=len(free_tonight), dirty=len(rooms.filtered(lambda r: r.hk_state in ("dirty", "cleaning")))),
            "manager": self.env.user.has_group("scidecs_hotel.group_hotel_manager"),
        }

    def _bar(self, night, index, start, today):
        booking, block = night.reservation_id, night.block_id
        if block:
            return {"key": "b%s-%s" % (block.id, index), "block_id": block.id, "room_id": night.room_id.id, "start": index, "span": 1,
                    "type_id": night.room_type_id.id, "cut": block.date_from < start, "css": "blocked", "label": block.reason,
                    "tip": self.env._("Out of order: %s", block.reason)}
        css = {"confirmed": "confirmed", "checked_in": "inhouse"}.get(booking.state, "left")
        if booking.is_late:
            css = "late"
        tip = "%s, %s\n%s - %s\n%s" % (
            booking.name, booking.guest_id.name, booking.checkin_date.strftime("%d %b"),
            booking.checkout_date.strftime("%d %b"), booking.group_id.name or "")
        return {"key": "r%s-%s" % (booking.id, index), "reservation_id": booking.id, "room_id": night.room_id.id, "start": index, "span": 1,
                "type_id": night.room_type_id.id, "cut": night.date == start and booking.checkin_date < start, "css": css,
                "label": booking.guest_id.name or "", "vip": booking.guest_id.vip, "tip": tip.strip()}

    @api.model
    def _lanes(self, bars):
        """Bookings without a room number may overlap: spread them over as few rows as possible."""
        lanes = []
        for bar in sorted(bars, key=lambda b: b["start"]):
            lane = next((l for l in lanes if l[-1]["start"] + l[-1]["span"] <= bar["start"]), None)
            if lane is None:
                lanes.append([bar])
            else:
                lane.append(bar)
        return lanes

    @api.model
    def open_list(self, kind):
        if kind == "dirty":
            action = self.env["ir.actions.actions"]._for_xml_id("scidecs_hotel.action_hotel_housekeeping")
            return action
        names = {"arrivals": self.env._("Arrivals"), "departures": self.env._("Departures"), "in_house": self.env._("In House")}
        return {"type": "ir.actions.act_window", "name": names[kind], "res_model": "hotel.reservation",
                "views": [[False, "list"], [False, "form"]], "domain": self._kinds()[kind]}
