# Property Rental

Units, leases and rent for landlords and small managers, with the whole year on one page: paid, late, not billed, empty.
Free, LGPL-3, for Odoo 17, 18, 19 and 20, Community and Enterprise. Published by [Scidecs](https://www.scidecs.com).

## Install

Copy `scidecs_property_rental` into your addons folder, restart Odoo, update the apps list and install **Property Rental**.
The user *Administrator* becomes *Rentals: Manager*. Give the roles to others in their user form.

## Use

1. **Rentals > Properties.** Add a building and its flats, shops or offices.
2. **Leases > New.** Unit, tenant, first and last day, rent a month. Press *Activate*.
3. Rent is billed by itself, a few days before each period. The invoices are drafts unless *Post Invoices* is on.
4. **Rent Roll** shows every unit and month. Click a month to open the invoice or the lease.
5. *Renew* makes the next lease with a new rent. *Give Notice* sets the last day.

For a lease that began before you used the app, set *Bill From*: earlier periods are not billed.

## How rent is worked out

- Rent is billed in advance for whole months: every month, 3 months, 6 months or year.
- A part month at the start or the end counts by its days: 16 of 31 days are 16/31 of the rent.
- The yearly increase starts with the first full month after each year. Rent of 1,000 with 10% is 1,100 in the second year
  and 1,210 in the third.
- Other charges, such as water, are billed with the rent and counted the same way. Taxes come from the item.
- If the last day moves out, the days that are missing are billed on their own.
- A period is never billed twice. If its invoice is cancelled or credited in full, it is billed again.

## Limits to know about

- If a lease ends earlier than billed, the app reminds you to make a credit note. It does not make it.
- A unit with an active lease can't be archived.
- The deposit is a record with a balance. It makes no accounting entry.
- The printed summary lists what is recorded. It is not a contract, and the app gives no legal advice.
- No tenant portal, owner statements, post-dated cheques, meter readings or selling of property.

## Who can do what

*Rentals: User* does the daily work and has Odoo's Invoicing rights. *Rentals: Manager* can also delete properties, units,
drafts and deposit lines, and correct a deposit line. An active lease can't be edited by anyone, only renewed, ended or cancelled.

## Development

`scripts/make_series.py <17|18|19|20> <dest>` writes the module for one Odoo version. The rents in the tests were worked
out by hand.

## Usage reporting and update alerts

The app sends nothing until an administrator allows it. After an install or upgrade from Apps, an administrator is asked once:
*Allow* or *No thanks*. Leaving the page counts as no. The answer can be changed in *Rentals > Updates & Alerts*.

If allowed, the app sends Scidecs a short report once a day and shows new versions and critical fixes on that screen. The report contains
an install ID, the Odoo address, company names and country, Odoo and app versions, user counts, record counts for this app and an alert contact if you entered one.
Never tenants, addresses, rents, amounts or the content of a lease. Scidecs may look up public information about your company to understand who uses its apps.
Privacy policy: https://www.scidecs.com/privacy

Each administrator gets one to-do per new version, removed after the upgrade.
