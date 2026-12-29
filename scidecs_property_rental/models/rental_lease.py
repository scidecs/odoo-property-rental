# -*- coding: utf-8 -*-
import calendar
import logging
from datetime import timedelta

import psycopg2
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .compat import refuse_values, without_defaults

_logger = logging.getLogger(__name__)

REMIND_DAYS = 60
OWN_STEPS = {"name", "state", "period_ids", "reminded_on", "previous_id", "next_lease_ids", "invoice_ids"}
# After the start these decide what was billed, so they are changed by Renew or Notice only
FIXED = {"unit_id", "partner_id", "date_start", "date_end", "rent", "interval", "increase", "bill_from"}


def last_of_month(day):
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


class RentalLease(models.Model):
    _name = "rental.lease"
    _description = "Lease"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date_start desc, id desc"
    _rec_names_search = ["name", "partner_id.name", "unit_id.name", "unit_id.property_id.name"]

    name = fields.Char(string="Lease", readonly=True, default="/", copy=False, required=True)
    state = fields.Selection([("draft", "Draft"), ("active", "Active"), ("ended", "Ended"), ("cancelled", "Cancelled")], string="Status",
                             default="draft", required=True, readonly=True, copy=False, tracking=True, index=True)
    unit_id = fields.Many2one("rental.unit", required=True, index=True, ondelete="restrict", tracking=True)
    property_id = fields.Many2one(related="unit_id.property_id", store=True, index=True)
    company_id = fields.Many2one(related="unit_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    partner_id = fields.Many2one("res.partner", string="Tenant", required=True, index=True, tracking=True)
    phone = fields.Char(related="partner_id.phone")
    user_id = fields.Many2one("res.users", string="Responsible", default=lambda self: self.env.user, domain=[("share", "=", False)])
    date_start = fields.Date(string="First Day", required=True, default=fields.Date.context_today, tracking=True)
    date_end = fields.Date(string="Last Day", tracking=True, help="Empty: until notice is given.")
    rent = fields.Monetary(string="Rent a Month", required=True, tracking=True)
    interval = fields.Selection([("1", "Month"), ("3", "3 Months"), ("6", "6 Months"), ("12", "Year")], string="Billed Every", default="1", required=True)
    increase = fields.Float(string="Yearly Increase %", digits=(5, 2), help="From the first full month after each year. 0 means the rent stays the same.")
    rent_now = fields.Monetary(compute="_compute_rent_now", string="Rent Today")
    days_before = fields.Integer(string="Bill Days Before", default=5, help="The invoice is made this many days before the period starts.")
    days_to_pay = fields.Integer(string="Days to Pay", default=5, help="Counted from the first day of the period.")
    post_invoices = fields.Boolean(string="Post Invoices", help="Off: they stay drafts until somebody posts them.")
    bill_from = fields.Date(string="Bill From", help="For a lease that began before you used this app: earlier periods are not billed.")
    product_id = fields.Many2one("product.product", string="Rent Item", required=True, domain=[("type", "=", "service")],
                                 default=lambda self: self.env.ref("scidecs_property_rental.product_rent", raise_if_not_found=False))
    tax_ids = fields.Many2many("account.tax", "rental_lease_tax_rel", "lease_id", "tax_id", string="Taxes", compute="_compute_tax_ids", store=True, readonly=False,
                               domain="[('type_tax_use', '=', 'sale'), ('company_id', 'parent_of', company_id)]")
    charge_ids = fields.One2many("rental.charge", "lease_id", string="Other Charges", copy=True)
    period_ids = fields.One2many("rental.period", "lease_id", string="Billed Periods", copy=False)
    amount_open = fields.Monetary(compute="_compute_amount_open", string="Open Amount")
    invoice_count = fields.Integer(compute="_compute_amount_open", string="Invoices")
    deposit = fields.Monetary(string="Agreed Deposit")
    deposit_ids = fields.One2many("rental.deposit", "lease_id", string="Deposit", copy=False)
    deposit_balance = fields.Monetary(compute="_compute_deposit_balance", store=True, string="Deposit Held")
    notice_on = fields.Date(string="Notice Given", readonly=True, copy=False, tracking=True)
    reminded_on = fields.Date(readonly=True, copy=False)
    previous_id = fields.Many2one("rental.lease", string="Renewal of", readonly=True, copy=False, index=True, ondelete="set null")
    next_lease_ids = fields.One2many("rental.lease", "previous_id", string="Renewed by")
    renewed = fields.Boolean(compute="_compute_renewed")
    note = fields.Text(string="Notes")

    # ------------------------------------------------------------------ computed
    @api.depends("name", "unit_id", "partner_id")
    def _compute_display_name(self):
        for lease in self:
            lease.display_name = "%s (%s)" % (lease.name or "", lease.partner_id.name or "") if lease.partner_id else lease.name or ""

    @api.depends("next_lease_ids.state")
    def _compute_renewed(self):
        for lease in self:
            lease.renewed = bool(lease.next_lease_ids.filtered(lambda other: other.state != "cancelled"))

    @api.depends("product_id", "company_id", "partner_id")
    def _compute_tax_ids(self):
        for lease in self:
            lease.tax_ids = self.env["rental.charge"]._taxes(lease.product_id, lease)

    @api.depends("rent", "increase", "date_start", "date_end")
    def _compute_rent_now(self):
        today = fields.Date.context_today(self)
        for lease in self:
            lease.rent_now = lease._rent_on(max(today, lease.date_start or today)) if lease.rent else 0.0

    @api.depends("period_ids.residual", "period_ids.invoice_id")
    def _compute_amount_open(self):
        for lease in self:
            lease.amount_open = sum(lease.period_ids.mapped("residual"))
            lease.invoice_count = len(lease.period_ids.invoice_id)

    @api.depends("deposit_ids.amount", "deposit_ids.kind")
    def _compute_deposit_balance(self):
        for lease in self:
            lease.deposit_balance = sum(move.amount if move.kind == "received" else -move.amount for move in lease.deposit_ids)

    # ------------------------------------------------------------------ checks
    @api.constrains("date_start", "date_end", "rent", "increase", "days_before", "days_to_pay", "deposit", "bill_from")
    def _check_lease(self):
        for lease in self:
            if lease.date_end and lease.date_end < lease.date_start:
                raise ValidationError(self.env._("The last day can't be before the first day."))
            if lease.rent < 0 or lease.deposit < 0 or lease.days_before < 0 or lease.days_to_pay < 0:
                raise ValidationError(self.env._("Rent, deposit and days can't be negative."))
            if not -50 <= lease.increase <= 100:
                raise ValidationError(self.env._("Check the yearly increase."))

    @api.constrains("state", "unit_id", "date_start", "date_end")
    def _check_overlap(self):
        """One unit, one tenant at a time. Drafts may overlap until one is activated."""
        for lease in self.filtered(lambda rec: rec.state in ("active", "ended")):
            domain = [("id", "!=", lease.id), ("unit_id", "=", lease.unit_id.id), ("state", "in", ("active", "ended")),
                      "|", ("date_end", "=", False), ("date_end", ">=", lease.date_start)]
            if lease.date_end:
                domain.append(("date_start", "<=", lease.date_end))
            other = self.sudo().search(domain, limit=1)
            if other:
                raise ValidationError(self.env._("%(unit)s is let to %(tenant)s in this time (%(lease)s).", unit=lease.unit_id.display_name,
                                                 tenant=other.partner_id.display_name, lease=other.name))

    # ------------------------------------------------------------------ records
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                refuse_values(self, vals, OWN_STEPS)
            self = without_defaults(self, OWN_STEPS)
        leases = super().create(vals_list)
        for lease in leases.filtered(lambda rec: rec.name == "/"):
            lease.sudo().name = self.env["ir.sequence"].with_company(lease.company_id).sudo().next_by_code("rental.lease") or "/"
        return leases

    def write(self, vals):
        if not self.env.su:
            refuse_values(self, vals, OWN_STEPS)
            changed = FIXED & set(vals)
            for lease in self:
                if changed and lease.state != "draft":
                    raise UserError(self.env._("%s is not a draft any more. Use Renew or Give Notice, or cancel it and make a new one.", lease.name))
        return super().write(vals)

    def unlink(self):
        if any(lease.state != "draft" or lease.period_ids or lease.deposit_ids for lease in self):
            raise UserError(self.env._("Only a draft without invoices and deposit can be deleted."))
        return super().unlink()

    def _set(self, **vals):
        self.check_access_for_step()
        self.sudo().write(vals)

    def check_access_for_step(self):
        """Every step needs the right to edit the lease."""
        if hasattr(models.BaseModel, "check_access"):
            self.check_access("write")
        else:
            self.check_access_rights("write")
            self.check_access_rule("write")

    def _check_state(self, *states):
        for lease in self:
            if lease.state not in states:
                raise UserError(self.env._("This step is not possible for %s now.", lease.name))

    # ------------------------------------------------------------------ steps
    def action_activate(self):
        for lease in self:
            lease._check_state("draft")
            if not lease.rent:
                raise UserError(self.env._("Type the rent first."))
            lease._set(state="active")
        return True

    def action_cancel(self):
        for lease in self:
            lease._check_state("draft", "active")
            if lease.period_ids.filtered("billed"):
                raise UserError(self.env._("%s has invoices. Give notice instead, or cancel the invoices first.", lease.name))
            if lease.deposit_balance:
                raise UserError(self.env._("Return the deposit of %s first.", lease.name))
            lease._set(state="cancelled")
        return True

    def _end_on(self, day, notice=True):
        """A new last day. What is billed beyond it has to be credited by hand, and the app says so."""
        self.ensure_one()
        self._check_state("active")
        if day < self.date_start:
            raise UserError(self.env._("The last day can't be before the first day."))
        self._set(date_end=day, reminded_on=False, **({"notice_on": fields.Date.context_today(self)} if notice else {}))
        beyond = self.period_ids.filtered(lambda period: period.billed and period.date_to > day)
        if beyond:
            self.message_post(body=self.env._("Rent is already billed until %(billed)s, but the lease ends on %(end)s. Make a credit note for the days in between.",
                                              billed=max(beyond.mapped("date_to")), end=day), subtype_xmlid="mail.mt_note")
            self.sudo().activity_schedule("mail.mail_activity_data_todo", user_id=(self.user_id or self.env.user).id,
                                          summary=self.env._("Credit rent billed after the last day"))

    def action_renew(self):
        self.ensure_one()
        self._check_state("active", "ended")
        if self.renewed:
            raise UserError(self.env._("%s is already renewed.", self.name))
        return {"type": "ir.actions.act_window", "name": self.env._("Renew Lease"), "res_model": "rental.renew", "view_mode": "form", "views": [(False, "form")],
                "target": "new", "context": {"default_lease_id": self.id, "default_kind": "renew"}}

    def action_notice(self):
        self.ensure_one()
        self._check_state("active")
        return {"type": "ir.actions.act_window", "name": self.env._("Give Notice"), "res_model": "rental.renew", "view_mode": "form", "views": [(False, "form")],
                "target": "new", "context": {"default_lease_id": self.id, "default_kind": "notice"}}

    def action_invoices(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.env._("Invoices"), "res_model": "account.move", "view_mode": "list,form",
                "views": [(False, "list"), (False, "form")], "domain": [("rental_lease_id", "=", self.id)], "context": {"create": False}}

    # ------------------------------------------------------------------ what a period costs
    def _rent_on(self, day, renewal=False):
        """The monthly rent in the month of ``day``: each full year adds the increase, from the first month that starts after it.
        A renewal starts a new count, so it takes over every year that is full on the day itself."""
        self.ensure_one()
        rent, first = self.rent, day if renewal else day.replace(day=1)
        years = relativedelta(first, self.date_start).years if first > self.date_start else 0
        for _year in range(years if self.increase else 0):
            rent = self.currency_id.round(rent * (1 + self.increase / 100.0))
        return rent

    def _months(self, date_from, date_to):
        """``[(first day in the month, share of the month)]``; a part month counts by its days."""
        parts, day = [], date_from
        while day <= date_to:
            end = min(last_of_month(day), date_to)
            parts.append((day, ((end - day).days + 1) / calendar.monthrange(day.year, day.month)[1]))
            day = end + timedelta(days=1)
        return parts

    def _period_amount(self, date_from, date_to):
        return self.currency_id.round(sum(self._rent_on(day) * share for day, share in self._months(date_from, date_to)))

    def _periods(self, until):
        """All billing periods that begin up to ``until``. They follow whole months, the first and last may be shorter."""
        self.ensure_one()
        periods, start, months = [], self.date_start, int(self.interval)
        while start <= until and (not self.date_end or start <= self.date_end):
            end = last_of_month(start.replace(day=1) + relativedelta(months=months - 1))
            end = min(end, self.date_end) if self.date_end else end
            if not self.bill_from or end >= self.bill_from:
                periods.append((max(start, self.bill_from) if self.bill_from else start, end))
            start = end + timedelta(days=1)
        return periods

    # ------------------------------------------------------------------ every day
    def _each(self, step):
        """Run ``step`` for each lease. One that fails is written down and does not hold up the others."""
        for lease in self:
            try:
                with self.env.cr.savepoint():
                    step(lease)
            except psycopg2.OperationalError:
                raise  # Odoo runs the job again
            except Exception as err:
                _logger.warning("Property Rental: the daily job failed for %s: %s", lease.name, err)
                title = self.env._("Rent could not be billed")
                if lease.user_id.active and title not in lease.activity_ids.mapped("summary"):
                    lease.activity_schedule("mail.mail_activity_data_todo", user_id=lease.user_id.id, summary=title, note=str(err))

    @api.model
    def _cron_daily(self):
        today = fields.Date.context_today(self)

        def finish(lease):
            lease._bill(lease.date_end)  # nothing is forgotten
            lease.sudo().state = "ended"

        def remind(lease):
            if lease.user_id.active:
                lease.activity_schedule("mail.mail_activity_data_todo", user_id=lease.user_id.id, date_deadline=today,
                                        summary=self.env._("Lease ends on %s: renew or find a new tenant", lease.date_end))
                lease.reminded_on = today

        self.search([("state", "=", "active"), ("date_end", "<", today)])._each(finish)
        self.search([("state", "=", "active")])._each(lambda lease: lease._bill_due())
        self.search([("state", "=", "active"), ("date_end", "!=", False), ("date_end", "<=", today + timedelta(days=REMIND_DAYS)),
                     ("reminded_on", "=", False), ("notice_on", "=", False)]).filtered(lambda rec: not rec.renewed)._each(remind)


class RentalCharge(models.Model):
    _name = "rental.charge"
    _description = "Lease: other charge"
    _order = "id"

    lease_id = fields.Many2one("rental.lease", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="lease_id.company_id", store=True)
    currency_id = fields.Many2one(related="lease_id.currency_id")
    product_id = fields.Many2one("product.product", string="Item", required=True, domain=[("type", "=", "service")])
    name = fields.Char(string="Description", compute="_compute_name", store=True, readonly=False, required=True, precompute=True)
    amount = fields.Monetary(string="Monthly", required=True)
    tax_ids = fields.Many2many("account.tax", "rental_charge_tax_rel", "charge_id", "tax_id", string="Taxes", compute="_compute_tax_ids", store=True, readonly=False,
                               domain="[('type_tax_use', '=', 'sale'), ('company_id', 'parent_of', company_id)]")

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                refuse_values(self, vals)
            self = without_defaults(self, set())
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            refuse_values(self, vals, {"lease_id"})
        return super().write(vals)

    @api.model
    def _taxes(self, product, lease):
        own = lease.company_id.sudo().parent_ids
        taxes = product.sudo().taxes_id.filtered(lambda tax: tax.company_id in own)
        position = self.env["account.fiscal.position"].sudo().with_company(lease.company_id)._get_fiscal_position(lease.partner_id)
        return position.map_tax(taxes) if position else taxes

    @api.depends("product_id")
    def _compute_name(self):
        for charge in self:
            charge.name = charge.product_id.display_name if charge.product_id else charge.name or ""

    @api.depends("product_id", "lease_id.partner_id")
    def _compute_tax_ids(self):
        for charge in self:
            charge.tax_ids = self._taxes(charge.product_id, charge.lease_id)

    @api.constrains("amount")
    def _check_amount(self):
        if any(charge.amount < 0 for charge in self):
            raise ValidationError(self.env._("A charge can't be negative."))


class RentalDeposit(models.Model):
    _name = "rental.deposit"
    _description = "Lease: deposit"
    _order = "date, id"

    lease_id = fields.Many2one("rental.lease", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="lease_id.company_id", store=True)
    currency_id = fields.Many2one(related="lease_id.currency_id")
    date = fields.Date(required=True, default=fields.Date.context_today)
    kind = fields.Selection([("received", "Received"), ("deducted", "Kept"), ("returned", "Returned")], default="received", required=True)
    amount = fields.Monetary(required=True)
    name = fields.Char(string="Note", help="For example the reason why an amount was kept.")

    @api.constrains("amount", "kind", "lease_id")
    def _check_deposit(self):
        for move in self:
            if move.amount <= 0:
                raise ValidationError(self.env._("Type an amount above zero."))
            if move.currency_id.compare_amounts(move.lease_id.deposit_balance, 0) < 0:
                raise ValidationError(self.env._("More would be returned or kept than was received."))
            if move.kind == "deducted" and not (move.name or "").strip():
                raise ValidationError(self.env._("Write down why the amount is kept."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                refuse_values(self, vals)
            self = without_defaults(self, set())
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            refuse_values(self, vals, {"lease_id"})
            if {"amount", "kind"} & set(vals) and not self.env.user.has_group("scidecs_property_rental.group_rental_manager"):
                raise UserError(self.env._("Only a manager can correct a deposit line. Add another line instead."))
        return super().write(vals)

    def unlink(self):
        leases = self.lease_id
        result = super().unlink()
        if any(lease.currency_id.compare_amounts(lease.deposit_balance, 0) < 0 for lease in leases):
            raise ValidationError(self.env._("More would be returned or kept than was received."))
        return result
