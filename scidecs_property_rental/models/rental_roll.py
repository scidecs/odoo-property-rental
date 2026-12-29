# -*- coding: utf-8 -*-
"""The rent roll: a row for each unit, a column for each month."""
import calendar
from datetime import date, timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools.misc import formatLang

USER = "scidecs_property_rental.group_rental_user"
# If two leases meet in one month, the one that needs attention is shown
WEIGHT = {"late": 6, "due": 5, "draft": 4, "open": 3, "paid": 2, "planned": 1, "before": 0.5, "empty": 0}


class RentalRoll(models.AbstractModel):
    _name = "rental.roll"
    _description = "Rent roll"

    @api.model
    def get_data(self, year=None, property_id=None):
        if not self.env.user.has_group(USER):
            raise AccessError(self.env._("Ask an administrator for a Rentals role."))
        today = fields.Date.context_today(self)
        year = year if isinstance(year, int) and not isinstance(year, bool) and 1990 <= year <= 2100 else today.year
        properties = self.env["rental.property"].search([("company_id", "in", self.env.companies.ids)])
        chosen = properties.filtered(lambda rec: rec.id == property_id) or properties
        units = self.env["rental.unit"].search([("property_id", "in", chosen.ids)])
        first, last = date(year, 1, 1), date(year, 12, 31)
        leases = self.env["rental.lease"].search([("unit_id", "in", units.ids), ("state", "in", ("active", "ended")), ("date_start", "<=", last),
                                                  "|", ("date_end", "=", False), ("date_end", ">=", first)], order="date_start")
        by_unit, groups = {}, []
        for lease in leases:
            by_unit.setdefault(lease.unit_id.id, []).append(lease)
        for rec in chosen:
            rows = [self._row(unit, by_unit.get(unit.id, []), year, today) for unit in units.filtered(lambda u: u.property_id == rec)]
            if rows:
                groups.append({"id": rec.id, "name": rec.name, "rows": rows})
        late = self.env["rental.period"].search([("company_id", "in", self.env.companies.ids), ("residual", ">", 0), ("date_due", "<", today), ("property_id", "in", chosen.ids)])
        return {
            "today": fields.Date.to_string(today), "year": year, "month": today.month if today.year == year else 0,
            "months": [calendar.month_abbr[m] for m in range(1, 13)], "groups": groups, "property_id": chosen.id if len(chosen) == 1 and property_id else False,
            "properties": [{"id": rec.id, "name": rec.name} for rec in properties],
            "stats": {"units": len(units), "empty": len(units.filtered(lambda u: u.state in ("empty", "reserved"))),
                      "ending": len(units.filtered(lambda u: u.state == "ending")), "late": len(late.lease_id),
                      "late_amount": [self._money(currency, sum(late.filtered(lambda p: p.currency_id == currency).mapped("residual"))) for currency in late.currency_id]},
        }

    @api.model
    def _money(self, currency, amount):
        return "%s %s" % (currency.symbol or currency.name, formatLang(self.env, amount, digits=currency.decimal_places))

    @api.model
    def _row(self, unit, leases, year, today):
        cells = []
        for month in range(1, 13):
            first, last = date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
            options = [self._cell(lease, first, last, today) for lease in leases if lease.date_start <= last and (not lease.date_end or lease.date_end >= first)]
            cell = max(options, key=lambda option: WEIGHT[option["status"]]) if options else {"status": "empty", "lease_id": False, "invoice_id": False, "text": self.env._("Empty")}
            cells.append(dict(cell, month=month))
        return {"id": unit.id, "name": unit.name, "tenant": unit.partner_id.name or "", "state": unit.state, "cells": cells}

    @api.model
    def _cell(self, lease, first, last, today):
        """One lease in one month. Of several invoices, or an invoice and a stretch without one, the worst is shown."""
        start, end = max(first, lease.date_start), min(last, lease.date_end or last)
        words = dict(draft=self.env._("Draft invoice"), open=self.env._("Not paid yet"), late=self.env._("Late"), paid=self.env._("Paid"),
                     due=self.env._("Not billed"), planned=self.env._("Planned"), before=self.env._("Before Bill From"))
        periods = lease.period_ids.filtered(lambda p: p.billed and p.date_from <= end and p.date_to >= start).sorted("date_from")
        options = [(period.status, period.invoice_id.id, period.total) for period in periods]
        if lease.bill_from and lease.bill_from > end:
            options.append(("before", False, None))
        else:
            day = max(start, lease.bill_from) if lease.bill_from else start
            for period in periods:  # where do the invoices of this month stop?
                day = max(day, period.date_to + timedelta(days=1)) if period.date_from <= day else day
            if day <= end:
                options.append(("due" if day <= today else "planned", False, lease._period_amount(day, end)))
        status, invoice_id, amount = max(options, key=lambda option: WEIGHT[option[0]])
        text = "%s: %s" % (lease.partner_id.name, words[status])
        if amount is not None:
            text += ", " + self._money(lease.currency_id, amount)
        ends = bool(lease.date_end and first <= lease.date_end <= last and not lease.renewed)
        if ends:
            text += ". " + self.env._("Ends on %s", fields.Date.to_string(lease.date_end))
        return {"status": status, "lease_id": lease.id, "invoice_id": invoice_id, "text": text, "ends": ends}
