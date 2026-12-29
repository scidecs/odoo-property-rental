# -*- coding: utf-8 -*-
from odoo import api, models

from .compat import OWN_GROUPS_FIELD


class ResGroups(models.Model):
    _inherit = "res.groups"

    @api.model
    def _rental_group_heading(self):
        """Show the two roles under one heading: a category up to Odoo 18, a privilege from 19."""
        roles = self.browse([self.env.ref("scidecs_property_rental.group_rental_" + r).id for r in ("user", "manager")])
        field, model = (("privilege_id", "res.groups.privilege") if "privilege_id" in self._fields
                        else ("category_id", "ir.module.category"))
        if roles[0][field]:
            return
        # First install: the administrator manages the rentals until roles are given out.
        self.env.ref("base.user_admin").write({OWN_GROUPS_FIELD: [(4, roles[1].id)]})
        heading = self.env[model].create({"name": "Rentals"})
        self.env["ir.model.data"].create({"module": "scidecs_property_rental", "name": "rental_role_heading", "model": model,
                                          "res_id": heading.id, "noupdate": True})
        roles.write({field: heading.id})
