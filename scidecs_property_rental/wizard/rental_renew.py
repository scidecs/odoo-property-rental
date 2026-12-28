# -*- coding: utf-8 -*-
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError


class RentalRenew(models.TransientModel):
    _name = "rental.renew"
    _description = "Renew a lease or give notice"

    lease_id = fields.Many2one("rental.lease", required=True, readonly=True, ondelete="cascade")
    kind = fields.Selection([("renew", "Renew"), ("notice", "Notice")], required=True, readonly=True)
    currency_id = fields.Many2one(related="lease_id.currency_id")
    old_rent = fields.Monetary(related="lease_id.rent_now", string="Rent Today", related_sudo=False)
    date_start = fields.Date(string="First Day", compute="_compute_date_start", compute_sudo=False, store=True, readonly=False)
    date_end = fields.Date(string="Last Day", compute="_compute_date_end", compute_sudo=False, store=True, readonly=False)
    rent = fields.Monetary(string="New Rent a Month", compute="_compute_rent", compute_sudo=False, store=True, readonly=False)
    keep_deposit = fields.Boolean(string="Move the Deposit", default=True, help="The deposit held is carried over to the new lease.")

    @api.model_create_multi
    def create(self, vals_list):
        leases = self.env["rental.lease"].browse([vals.get("lease_id") or self.env.context.get("default_lease_id") for vals in vals_list])
        leases.check_access_for_step()  # a lease of another company tells nothing here
        return super().create(vals_list)

    # One method for each field: a value that is typed for one must not keep the others empty.
    def _new_start(self):
        lease, today = self.lease_id, fields.Date.context_today(self)
        return lease.date_end + timedelta(days=1) if lease.date_end else today + relativedelta(months=1, day=1)

    @api.depends("lease_id", "kind")
    def _compute_date_start(self):
        for wizard in self:
            wizard.date_start = wizard._new_start() if wizard.kind == "renew" else False

    @api.depends("lease_id", "kind")
    def _compute_date_end(self):
        for wizard in self:
            wizard.date_end = wizard._new_start() + relativedelta(years=1, days=-1) if wizard.kind == "renew" else (
                wizard.lease_id.date_end or fields.Date.context_today(wizard) + relativedelta(months=1, day=31))

    @api.depends("lease_id", "kind")
    def _compute_rent(self):
        for wizard in self:
            wizard.rent = wizard.lease_id._rent_on(wizard._new_start(), renewal=True) if wizard.kind == "renew" and wizard.lease_id else 0

    def action_confirm(self):
        self.ensure_one()
        lease = self.lease_id
        if self.kind == "notice":
            if not self.date_end:
                raise UserError(self.env._("Type the last day."))
            lease._end_on(self.date_end)
            return {"type": "ir.actions.act_window_close"}
        lease._check_state("active", "ended")
        if lease.renewed:
            raise UserError(self.env._("%s is already renewed.", lease.name))
        if not self.date_start or self.date_start <= lease.date_start:
            raise UserError(self.env._("The new lease has to start after the first day of the old one."))
        if lease.state == "active" and (not lease.date_end or lease.date_end >= self.date_start):
            lease._end_on(self.date_start - timedelta(days=1), notice=False)
        new = lease.copy({"date_start": self.date_start, "date_end": self.date_end, "rent": self.rent, "bill_from": False})
        new.sudo().write({"previous_id": lease.id})
        new.action_activate()
        if self.keep_deposit and lease.deposit_balance > 0:
            amount = lease.deposit_balance
            self.env["rental.deposit"].create([
                {"lease_id": lease.id, "kind": "returned", "amount": amount, "name": self.env._("Carried over to %s", new.name)},
                {"lease_id": new.id, "kind": "received", "amount": amount, "name": self.env._("Carried over from %s", lease.name)}])
        return {"type": "ir.actions.act_window", "res_model": "rental.lease", "res_id": new.id, "view_mode": "form", "views": [(False, "form")], "target": "current"}
