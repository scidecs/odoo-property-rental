/** @odoo-module **/
// Written for OWL 2 (Odoo 17 to 19) and OWL 3 (Odoo 20): plain hooks, no static props on OWL 3, "this." in templates.
import * as owl from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class RentRoll extends owl.Component {
    static template = "scidecs_property_rental.Roll";

    setup() {
        if (owl.useProps) {
            this.props = owl.useProps(); // Owl 3 (Odoo 20)
        }
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.state = (owl.proxy || owl.useState)({ data: false });
        this.turn = 0;
        owl.onWillStart(() => this.load());
    }

    async load(year, propertyId) {
        const turn = ++this.turn;
        const now = this.state.data;
        const data = await this.orm.call("rental.roll", "get_data", [
            year || (now && now.year) || null,
            propertyId === undefined ? (now && now.property_id) || null : propertyId,
        ]);
        if (turn === this.turn) {
            this.state.data = data;
        }
    }

    get legend() {
        return [
            ["paid", _t("Paid")],
            ["open", _t("Not paid yet")],
            ["late", _t("Late")],
            ["draft", _t("Draft invoice")],
            ["due", _t("Not billed")],
            ["planned", _t("Planned")],
            ["before", _t("Before Bill From")],
            ["empty", _t("Empty")],
        ];
    }

    mark(cell) {
        return { paid: "\u2713", open: "\u2022", late: "!", draft: "D", due: "?", planned: "", before: "-", empty: "" }[cell.status];
    }

    choose(ev) {
        return this.load(null, parseInt(ev.target.value) || null);
    }

    record(model, id) {
        return this.actionService.doAction({ type: "ir.actions.act_window", res_model: model, res_id: id, views: [[false, "form"]] });
    }

    press(cell, row) {
        if (cell.invoice_id) {
            return this.record("account.move", cell.invoice_id);
        }
        return cell.lease_id ? this.record("rental.lease", cell.lease_id) : this.record("rental.unit", row.id);
    }

    get chosen() {
        const id = this.state.data.property_id;
        return id ? [["property_id", "=", id]] : [];
    }

    openLate() {
        return this.actionService.doAction({
            type: "ir.actions.act_window", name: _t("Late Rent"), res_model: "rental.period", views: [[false, "list"]],
            domain: [["residual", ">", 0], ["date_due", "<", this.state.data.today], ...this.chosen],
        });
    }

    openUnits(states) {
        return this.actionService.doAction({
            type: "ir.actions.act_window", name: _t("Units"), res_model: "rental.unit", views: [[false, "list"], [false, "form"]], domain: [["state", "in", states], ...this.chosen],
        });
    }
}

if (!owl.useProps) {
    RentRoll.props = ["*"];
}

registry.category("actions").add("scidecs_property_rental.roll", RentRoll);
