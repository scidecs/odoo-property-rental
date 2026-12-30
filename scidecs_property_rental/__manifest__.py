# -*- coding: utf-8 -*-
{
    "name": "Property Rental",
    "summary": "Units, leases and rent, with the whole year on one page",
    "description": """
Property Rental
===============
Units, leases and rent, with the whole year on one page. Free, for Odoo 17, 18, 19 and 20, Community and Enterprise.

What this app sends: nothing, until an administrator allows it. It then sends Scidecs, once a day and after an update,
an install ID, the Odoo address, company names and country, Odoo and app versions, user counts, record counts for this app and an alert contact if you entered one.
Never tenants, addresses, rents, amounts or the content of a lease. Scidecs may look up public information about your company to understand who uses its apps.
Privacy policy: www.scidecs.com/privacy
""",
    "version": "18.0.1.0.1",
    "category": "Services/Real Estate",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-property-rental",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "web", "mail", "account"],
    "data": [
        "security/groups.xml",
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "data/rental_data.xml",
        "report/lease_summary.xml",
        "views/rental_property_views.xml",
        "views/rental_lease_views.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
    ],
    "assets": {"web.assets_backend": ["scidecs_property_rental/static/src/roll/*"]},
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}
