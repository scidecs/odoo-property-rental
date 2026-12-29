# -*- coding: utf-8 -*-
"""Small shims so one code base installs on Odoo 17, 18, 19 and 20."""
from odoo import _
from odoo import models, release
from odoo.exceptions import AccessError

ODOO_MAJOR = int(str(release.version_info[0]).split("~")[-1].split(".")[0])

# Odoo 19+ ignores ``_sql_constraints``; ``models.Constraint`` does not exist on
# Odoo 18. Both forms yield the same PostgreSQL constraint name.
HAS_CONSTRAINT = hasattr(models, "Constraint")

# ``type='json'`` is a deprecated alias of ``jsonrpc`` since Odoo 19.
JSON_ROUTE = "jsonrpc" if ODOO_MAJOR >= 19 else "json"


def sql_constraints(namespace, *specs):
    """Declare ``(key, definition, message)`` constraints in a model body."""
    if HAS_CONSTRAINT:
        for key, definition, message in specs:
            namespace["_%s" % key] = models.Constraint(definition, message)
    else:
        namespace["_sql_constraints"] = [tuple(spec) for spec in specs]


def has_field(env, model, field):
    return field in env[model]._fields

# The groups given to a user directly.
OWN_GROUPS_FIELD = "group_ids" if ODOO_MAJOR >= 19 else "groups_id"


def refuse_values(records, vals, protected=()):
    """Odoo lets anyone with write access store a value in a field that is normally worked out, such as a total.
    Refuse those, and the ones only the app's own steps may set."""
    for name in vals:
        field = records._fields.get(name)
        if field and (name in protected or field.related or (field.compute and field.readonly)):
            raise AccessError(_("%s can't be typed in. The app fills it in.", field._description_string(records.env)))


def without_defaults(records, names):
    """``default_...`` keys in the context of a call are values too: drop those for ``names`` and for worked out fields."""
    def allowed(key):
        field = records._fields.get(key[8:]) if key.startswith("default_") else None
        return not field or not (key[8:] in names or field.related or (field.compute and field.readonly))
    return records.with_context({key: value for key, value in records.env.context.items() if allowed(key)}) if any(
        not allowed(key) for key in records.env.context) else records
