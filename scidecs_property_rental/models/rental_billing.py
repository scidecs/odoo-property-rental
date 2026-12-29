# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import format_date

from .compat import sql_constraints


class RentalPeriod(models.Model):
    """One billed stretch of a lease. Nobody edits these: they are made together with the invoice."""
    _name = "rental.period"
    _description = "Billed rent period"
    _order = "date_from desc, id desc"

    lease_id = fields.Many2one("rental.lease", required=True, ondelete="cascade", index=True)
    unit_id = fields.Many2one(related="lease_id.unit_id", store=True, index=True)
    property_id = fields.Many2one(related="lease_id.property_id", store=True)
    partner_id = fields.Many2one(related="lease_id.partner_id", store=True, string="Tenant")
    company_id = fields.Many2one(related="lease_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="lease_id.currency_id")
    date_from = fields.Date(string="From", required=True)
    date_to = fields.Date(string="To", required=True)
    rent = fields.Monetary(required=True)
    invoice_id = fields.Many2one("account.move", ondelete="set null", index=True)
    billed = fields.Boolean(compute="_compute_from_invoice", store=True, compute_sudo=True)
    total = fields.Monetary(compute="_compute_from_invoice", store=True, compute_sudo=True, string="Invoiced")
    residual = fields.Monetary(compute="_compute_from_invoice", store=True, compute_sudo=True, string="Still Open")
    date_due = fields.Date(related="invoice_id.invoice_date_due", string="Due", store=True)
    status = fields.Selection([("draft", "Draft"), ("open", "Open"), ("late", "Late"), ("paid", "Paid"), ("void", "Not Billed")], compute="_compute_status")

    sql_constraints(locals(), ("period_uniq", "UNIQUE(lease_id, date_from)", "This period is already billed."))

    @api.depends("invoice_id.state", "invoice_id.payment_state", "invoice_id.amount_total", "invoice_id.amount_residual")
    def _compute_from_invoice(self):
        for period in self:
            move = period.invoice_id
            period.billed = bool(move) and move.state != "cancel" and move.payment_state != "reversed"
            period.total = move.amount_total if period.billed else 0.0
            # "In payment" is paid for the tenant, also where Odoo keeps the amount open until the bank statement
            period.residual = move.amount_residual if period.billed and move.state == "posted" and move.payment_state not in ("paid", "in_payment") else 0.0

    @api.depends("billed", "residual", "date_due", "invoice_id.state")
    def _compute_status(self):
        today = fields.Date.context_today(self)
        for period in self:
            if not period.billed:
                period.status = "void"
            elif period.sudo().invoice_id.state == "draft":
                period.status = "draft"
            elif period.currency_id.is_zero(period.residual):
                period.status = "paid"
            else:
                period.status = "late" if period.date_due and period.date_due < today else "open"


class AccountMove(models.Model):
    _inherit = "account.move"

    rental_lease_id = fields.Many2one("rental.lease", string="Lease", readonly=True, copy=True, index=True, ondelete="restrict")


class RentalLease(models.Model):
    _inherit = "rental.lease"

    def action_bill(self):
        """Bill what is due today, without waiting for the daily job."""
        made = self._bill_due()
        if not made:
            raise UserError(_("Nothing is due yet. The next invoice is made %s days before the period starts.", self[:1].days_before))
        return self[:1].action_invoices() if len(self) == 1 else True

    def _bill_due(self):
        made = self.env["account.move"]
        for lease in self:
            made |= lease._bill(fields.Date.context_today(lease) + timedelta(days=lease.days_before))
        return made

    def _bill(self, until):
        """An invoice for every period that starts up to ``until`` and has none. Safe to run as often as you like."""
        self.ensure_one()
        self._check_state("active", "ended")
        self.check_access_for_step()
        self.env.cr.execute("SELECT id FROM rental_lease WHERE id = %s FOR UPDATE", (self.id,))
        self.period_ids.invalidate_recordset()
        known = {period.date_from: period for period in self.period_ids}
        invoices = self.env["account.move"]
        for date_from, date_to in self._not_billed(until, known):
            period = known.get(date_from)
            invoice = self._make_invoice(date_from, date_to)
            values = {"date_to": date_to, "rent": self._period_amount(date_from, date_to), "invoice_id": invoice.id}
            if period:  # the invoice was cancelled or credited in full
                period.sudo().write(values)
            else:
                self.env["rental.period"].sudo().create(dict(values, lease_id=self.id, date_from=date_from))
            if self.post_invoices:
                invoice.action_post()
            invoices |= invoice
        return invoices

    def _not_billed(self, until, known):
        """The stretches up to ``until`` without an invoice. A last day that moved out leaves a stretch inside a month."""
        for date_from, date_to in self._periods(until):
            day = date_from
            while day <= date_to:
                period = known.get(day)
                if period and period.billed:
                    day = period.date_to + timedelta(days=1)
                    continue
                later = [other.date_from for other in known.values() if other.billed and day < other.date_from <= date_to]
                end = min(later) - timedelta(days=1) if later else date_to
                yield day, end
                day = end + timedelta(days=1)

    def _make_invoice(self, date_from, date_to):
        self.ensure_one()
        lang = {"lang": self.partner_id.lang or self.env.lang}
        me = self.with_context(**lang)
        share = sum(part for _day, part in self._months(date_from, date_to))
        text = "%s - %s" % (format_date(me.env, date_from), format_date(me.env, date_to))
        lines = [(0, 0, {"product_id": self.product_id.id, "name": _("Rent %(unit)s, %(period)s", unit=self.unit_id.display_name, period=text), "quantity": 1,
                         "price_unit": self._period_amount(date_from, date_to), "tax_ids": [(6, 0, self.tax_ids.ids)]})]
        lines += [(0, 0, {"product_id": charge.product_id.id, "name": "%s, %s" % (charge.name, text), "quantity": 1,
                          "price_unit": self.currency_id.round(charge.amount * share), "tax_ids": [(6, 0, charge.tax_ids.ids)]}) for charge in self.charge_ids if charge.amount]
        today = fields.Date.context_today(self)
        position = self.env["account.fiscal.position"].with_company(self.company_id)._get_fiscal_position(self.partner_id)
        return self.env["account.move"].with_company(self.company_id).with_context(**lang).create({
            "move_type": "out_invoice", "partner_id": self.partner_id.id, "rental_lease_id": self.id, "currency_id": self.currency_id.id,
            "invoice_date": today, "invoice_date_due": max(today, date_from + timedelta(days=self.days_to_pay)), "invoice_payment_term_id": False,
            "invoice_origin": self.name, "fiscal_position_id": position.id if position else False, "invoice_line_ids": lines})
