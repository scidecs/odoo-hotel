/** @odoo-module **/
// Written for OWL 2 (Odoo 18, 19) and OWL 3 (Odoo 20): plain hooks, no static props on OWL 3, "this." in templates.
import * as owl from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

const reactive = owl.proxy || owl.useState;

export class HotelBoard extends owl.Component {
    static template = "scidecs_hotel.Board";

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");
        this.state = reactive({ data: null, days: window.innerWidth < 768 ? 7 : 14, closed: {} });
        owl.onWillStart(() => this.load());
        const refresh = () => {
            if (!document.hidden && !document.querySelector(".modal")) {
                this.load();
            }
        };
        // Two receptionists see each other's bookings without reloading the page.
        owl.onMounted(() => {
            this.timer = setInterval(refresh, 60000);
        });
        owl.onWillUnmount(() => clearInterval(this.timer));
    }

    async load(start) {
        const from = start || (this.state.data && this.state.data.start) || false;
        this.state.data = await this.orm.call("hotel.board", "get_data", [from, this.state.days]);
    }

    get columns() {
        return `grid-template-columns: repeat(${this.state.data.days.length}, minmax(0, 1fr));`;
    }

    // A stay is drawn from the middle of the arrival day to the middle of the departure day.
    barStyle(bar) {
        const width = 100 / this.state.data.days.length;
        const left = bar.cut ? 0 : bar.start + 0.5;
        const right = Math.min(bar.start + bar.span + 0.5, this.state.data.days.length);
        return `left: calc(${left * width}% + 1px); width: calc(${(right - left) * width}% - 3px);`;
    }

    shift(days) {
        const date = new Date(this.state.data.start + "T12:00:00Z");
        date.setUTCDate(date.getUTCDate() + days);
        return this.load(date.toISOString().slice(0, 10));
    }

    goToday() {
        this.state.data.start = "";
        return this.load();
    }

    goTo(ev) {
        if (ev.target.value) {
            this.load(ev.target.value);
        }
    }

    setDays(days) {
        this.state.days = days;
        return this.load();
    }

    toggle(typeId) {
        this.state.closed = { ...this.state.closed, [typeId]: !this.state.closed[typeId] };
    }

    dialog(model, name, context) {
        return this.actionService.doAction(
            { type: "ir.actions.act_window", name, res_model: model, views: [[false, "form"]], target: "new", context },
            { onClose: () => this.load() }
        );
    }

    newBooking(date, room, typeId) {
        if (date && date < this.state.data.today) {
            this.notification.add(_t("That day has passed."), { type: "warning" });
            return;
        }
        const context = {};
        if (date) {
            context.default_checkin_date = date;
        }
        if (room) {
            context.default_room_id = room.id;
        }
        if (typeId) {
            context.default_room_type_id = typeId;
        }
        return this.dialog("hotel.quick.booking", _t("New Booking"), context);
    }

    setupRooms() {
        return this.dialog("hotel.room.setup", _t("Set Up Rooms"), {});
    }

    openBar(bar) {
        if (bar.block_id) {
            return this.actionService.doAction({
                type: "ir.actions.act_window", res_model: "hotel.room.block", res_id: bar.block_id,
                views: [[false, "form"]], target: "new", name: _t("Out of Order"),
            }, { onClose: () => this.load() });
        }
        return this.actionService.doAction({
            type: "ir.actions.act_window", res_model: "hotel.reservation", res_id: bar.reservation_id,
            views: [[false, "form"]], target: "current",
        });
    }

    async openList(kind) {
        this.actionService.doAction(await this.orm.call("hotel.board", "open_list", [kind]));
    }
}

if (!owl.useProps) {
    HotelBoard.props = ["*"];
}

registry.category("actions").add("scidecs_hotel.board", HotelBoard);
