# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .compat import refuse_values, sql_constraints, without_defaults

KINDS = [("flat", "Flat"), ("house", "House"), ("shop", "Shop"), ("office", "Office"), ("storage", "Storage"), ("parking", "Parking"), ("other", "Other")]


class RentalProperty(models.Model):
    _name = "rental.property"
    _description = "Property"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name"

    name = fields.Char(required=True, tracking=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    street = fields.Char()
    zip = fields.Char(string="ZIP")
    city = fields.Char()
    country_id = fields.Many2one("res.country")
    image_1920 = fields.Image(string="Picture", max_width=1600, max_height=1600)
    note = fields.Text(string="Notes")
    unit_ids = fields.One2many("rental.unit", "property_id", string="Units")
    unit_count = fields.Integer(compute="_compute_unit_count", string="Number of Units")
    empty_count = fields.Integer(compute="_compute_unit_count", string="Empty")

    @api.depends("unit_ids", "unit_ids.lease_ids.state", "unit_ids.lease_ids.date_start", "unit_ids.lease_ids.date_end")
    def _compute_unit_count(self):
        for rec in self:
            rec.unit_count = len(rec.unit_ids)
            rec.empty_count = len(rec.unit_ids.filtered(lambda unit: unit.state in ("empty", "reserved")))

    def write(self, vals):
        if not self.env.su:
            refuse_values(self, vals)
        if vals.get("active") is False:
            self.unit_ids._check_not_let()
        if "company_id" in vals and any(rec.company_id.id != vals["company_id"] and rec.unit_ids.lease_ids for rec in self):
            raise ValidationError(self.env._("A property with leases can't move to another company."))
        return super().write(vals)


class RentalUnit(models.Model):
    _name = "rental.unit"
    _description = "Rental unit"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "property_id, sequence, name"

    name = fields.Char(string="Unit", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    property_id = fields.Many2one("rental.property", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="property_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    kind = fields.Selection(KINDS, default="flat", required=True)
    floor = fields.Char()
    rooms = fields.Float(digits=(6, 1))
    area = fields.Float(digits=(10, 2))
    area_unit = fields.Selection([("m2", "m²"), ("ft2", "sq ft")], default="m2", required=True)
    asking_rent = fields.Monetary(string="Asking Rent", help="For a month.")
    note = fields.Text(string="Notes")
    lease_ids = fields.One2many("rental.lease", "unit_id", string="Leases")
    lease_id = fields.Many2one("rental.lease", compute="_compute_state", string="Current Lease")
    partner_id = fields.Many2one("res.partner", compute="_compute_state", string="Tenant")
    state = fields.Selection([("let", "Let"), ("ending", "Ending"), ("reserved", "Reserved"), ("empty", "Empty")],
                             compute="_compute_state", search="_search_state", string="Status")

    sql_constraints(locals(), ("name_uniq", "UNIQUE(property_id, name)", "This unit is already in the property."))

    @api.depends("name", "property_id.name")
    def _compute_display_name(self):
        for unit in self:
            unit.display_name = "%s, %s" % (unit.property_id.name or "", unit.name or "")

    @api.depends("lease_ids.state", "lease_ids.date_start", "lease_ids.date_end", "lease_ids.next_lease_ids")
    def _compute_state(self):
        today = fields.Date.context_today(self)
        for unit in self:
            active = unit.lease_ids.filtered(lambda lease: lease.state == "active")
            now = active.filtered(lambda lease: lease.date_start <= today and (not lease.date_end or lease.date_end >= today))[:1]
            later = active.filtered(lambda lease: lease.date_start > today)
            unit.lease_id = now
            unit.partner_id = now.partner_id
            unit.state = ("reserved" if later else "empty") if not now else "ending" if now.date_end and not later and (
                now.notice_on or (now.date_end - today).days <= 60) else "let"

    @api.model
    def _search_state(self, operator, value):
        if operator not in ("=", "!=", "in", "not in"):
            raise ValidationError(self.env._("Search the status by one of its values."))
        wanted = set(value) if isinstance(value, (list, tuple, set)) or hasattr(value, "__iter__") and not isinstance(value, str) else {value}
        found = self.with_context(active_test=False).search([]).filtered(lambda unit: unit.state in wanted)
        return [("id", "in" if operator in ("=", "in") else "not in", found.ids)]

    @api.constrains("rooms", "area", "asking_rent")
    def _check_unit(self):
        for unit in self:
            if min(unit.rooms, unit.area, unit.asking_rent) < 0:
                raise ValidationError(self.env._("Rooms, area and rent can't be negative."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                refuse_values(self, vals)
            self = without_defaults(self, set())
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            refuse_values(self, vals)
        if vals.get("active") is False:
            self._check_not_let()
        if "property_id" in vals:
            company = self.env["rental.property"].browse(vals["property_id"]).company_id
            if any(unit.lease_ids and unit.company_id != company for unit in self):
                raise ValidationError(self.env._("A unit with leases can't move to a property of another company."))
        return super().write(vals)

    def _check_not_let(self):
        """Rent would go on being billed for something nobody sees any more."""
        let = self.filtered(lambda unit: unit.lease_ids.filtered(lambda lease: lease.state == "active"))
        if let:
            raise ValidationError(self.env._("These units have an active lease and can't be archived: %s.", ", ".join(let.mapped("display_name"))))

    def action_new_lease(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.env._("New Lease"), "res_model": "rental.lease", "view_mode": "form", "views": [(False, "form")],
                "context": {"default_unit_id": self.id, "default_rent": self.asking_rent}}
