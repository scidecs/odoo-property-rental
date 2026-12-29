# -*- coding: utf-8 -*-
from datetime import date
from unittest.mock import patch

from odoo import fields
from odoo.fields import Command

from ..models.compat import OWN_GROUPS_FIELD


class RentalMixin:
    """A house with two flats and one tenant. ``self._on(day)`` moves the calendar."""

    @classmethod
    def _set_up_rental(cls):
        env = cls.env
        cls.company = env.company
        cls.user = cls._user("user", "scidecs_property_rental.group_rental_user")
        cls.manager = cls._user("manager", "scidecs_property_rental.group_rental_manager")
        cls.outsider = cls._user("outsider")
        cls.tenant, cls.tenant2 = env["res.partner"].create([{"name": "Marta Lind"}, {"name": "Tariq Aziz"}])
        cls.house = env["rental.property"].create({"name": "Lake House", "unit_ids": [Command.create({"name": "1A", "asking_rent": 900}), Command.create({"name": "1B"})]})
        cls.flat, cls.flat2 = cls.house.unit_ids
        cls.tax = env["account.tax"].create({"name": "Rental 10%", "amount": 10, "type_tax_use": "sale", "company_id": cls.company.id})
        cls.water = env["product.product"].create({"name": "Water", "type": "service", "taxes_id": [Command.set(cls.tax.ids)]})

    @classmethod
    def _user(cls, name, *groups, companies=None):
        companies = companies or cls.env.company
        return cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": name.title(), "login": "rental_%s" % name, "password": "rental_%s" % name, "email": "%s@example.com" % name,
            "company_id": companies[0].id, "company_ids": [Command.set(companies.ids)],
            OWN_GROUPS_FIELD: [Command.set([cls.env.ref(group).id for group in ("base.group_user", *groups)])]})

    def _on(self, day):
        """Today is ``day`` for everything the app decides by date."""
        day = fields.Date.to_date(day)
        return patch.object(fields.Date, "context_today", staticmethod(lambda *_args, **_kw: day))

    def _lease(self, activate=True, user=None, **vals):
        lease = self.env["rental.lease"].with_user(user or self.user).create(dict(
            {"unit_id": self.flat.id, "partner_id": self.tenant.id, "date_start": date(2026, 1, 1), "date_end": date(2026, 12, 31), "rent": 1000}, **vals))
        if activate:
            lease.action_activate()
        return lease

    def _spans(self, lease, until):
        return [(str(first), str(last), round(lease._period_amount(first, last), 2)) for first, last in lease._periods(fields.Date.to_date(until))]
