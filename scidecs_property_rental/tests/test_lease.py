# -*- coding: utf-8 -*-
from datetime import date
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, TransactionCase, tagged
from odoo.tools import mute_logger

from .common import RentalMixin


@tagged("post_install", "-at_install")
class TestRentalLease(RentalMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._set_up_rental()

    # ------------------------------------------------------------------ periods and amounts
    def test_whole_months(self):
        self.assertEqual(self._spans(self._lease(), "2026-03-15"), [
            ("2026-01-01", "2026-01-31", 1000), ("2026-02-01", "2026-02-28", 1000), ("2026-03-01", "2026-03-31", 1000)])

    def test_part_months_by_days(self):
        lease = self._lease(date_start=date(2026, 1, 16), date_end=date(2026, 3, 10), rent=930)
        # 16 of 31 days: 480; February whole; 10 of 31 days: 300
        self.assertEqual(self._spans(lease, "2026-12-31"), [("2026-01-16", "2026-01-31", 480), ("2026-02-01", "2026-02-28", 930), ("2026-03-01", "2026-03-10", 300)])

    def test_quarters_and_years(self):
        self.assertEqual(self._spans(self._lease(interval="3", date_start=date(2026, 2, 1)), "2026-12-31"), [
            ("2026-02-01", "2026-04-30", 3000), ("2026-05-01", "2026-07-31", 3000), ("2026-08-01", "2026-10-31", 3000), ("2026-11-01", "2026-12-31", 2000)])
        self.assertEqual(self._spans(self._lease(unit_id=self.flat2.id, interval="12", date_end=False), "2027-02-01"), [
            ("2026-01-01", "2026-12-31", 12000), ("2027-01-01", "2027-12-31", 12000)])

    def test_yearly_increase(self):
        lease = self._lease(increase=10, date_end=False)
        self.assertEqual([lease._rent_on(date(2026, 12, 1)), lease._rent_on(date(2027, 1, 1)), lease._rent_on(date(2028, 1, 1))], [1000, 1100, 1210])
        middle = self._lease(unit_id=self.flat2.id, increase=10, date_start=date(2026, 1, 16), date_end=False)
        self.assertEqual([middle._rent_on(date(2027, 1, 20)), middle._rent_on(date(2027, 2, 1))], [1000, 1100])
        yearly = self._lease(activate=False, increase=10, interval="12", date_start=date(2026, 7, 1), date_end=False)
        self.assertEqual(yearly._period_amount(date(2026, 7, 1), date(2027, 6, 30)), 12000)
        self.assertEqual(yearly._period_amount(date(2027, 7, 1), date(2028, 6, 30)), 13200)

    def test_leap_year_start(self):
        lease = self._lease(date_start=date(2024, 2, 29), date_end=False, increase=10)
        self.assertEqual([lease._rent_on(date(2025, 2, 1)), lease._rent_on(date(2025, 3, 1))], [1000, 1100])

    def test_lease_taken_over_later(self):
        lease = self._lease(date_start=date(2024, 5, 1), date_end=False, bill_from=date(2026, 3, 1))
        self.assertEqual(self._spans(lease, "2026-04-01"), [("2026-03-01", "2026-03-31", 1000), ("2026-04-01", "2026-04-30", 1000)])

    # ------------------------------------------------------------------ invoices
    def test_billing_is_never_double(self):
        lease = self._lease(charge_ids=[Command.create({"product_id": self.water.id, "amount": 50})])
        with self._on("2025-12-20"), self.assertRaises(UserError):
            lease.action_bill()
        with self._on("2025-12-27"):
            lease.action_bill()
            self.env["rental.lease"]._cron_daily()
            self.env["rental.lease"]._cron_daily()
        invoice = lease.period_ids.invoice_id
        self.assertEqual(len(invoice), 1)
        self.assertEqual((invoice.amount_untaxed, invoice.amount_total, str(invoice.invoice_date_due), invoice.state), (1050, 1055, "2026-01-06", "draft"))
        self.assertEqual((lease.period_ids.status, lease.amount_open), ("draft", 0))
        with self._on("2026-02-28"):
            self.env["rental.lease"]._cron_daily()
        self.assertEqual(len(lease.period_ids), 3)

    def test_posted_paid_and_late(self):
        lease = self._lease(post_invoices=True)
        with self._on("2025-12-28"):
            lease.action_bill()
        period = lease.period_ids
        with self._on("2026-01-05"):
            period.invalidate_recordset(["status"])
            self.assertEqual((period.status, lease.amount_open), ("open", 1000))
        with self._on("2026-01-07"):
            period.invalidate_recordset(["status"])
            self.assertEqual(period.status, "late")
        self.env["account.payment.register"].with_context(active_model="account.move", active_ids=period.invoice_id.ids).create({})._create_payments()
        period.invalidate_recordset(["status"])
        self.assertEqual((period.status, lease.amount_open), ("paid", 0))

    def test_cancelled_or_credited_invoice_is_billed_again(self):
        lease = self._lease(post_invoices=True)
        with self._on("2025-12-28"):
            lease.action_bill()
            first = lease.period_ids.invoice_id
            first._reverse_moves([{"invoice_date": date(2025, 12, 28)}], cancel=True)
            self.assertFalse(lease.period_ids.billed)
            lease.action_bill()
            second = lease.period_ids.invoice_id
            self.assertNotEqual(first, second)
            second.button_draft()
            second.button_cancel()
            lease.action_bill()
        self.assertEqual((len(lease.period_ids), lease.period_ids.billed), (1, True))

    def test_rent_with_tax(self):
        lease = self._lease(tax_ids=[Command.set(self.tax.ids)])
        with self._on("2025-12-28"):
            lease.action_bill()
        self.assertEqual(lease.period_ids.total, 1100)

    # ------------------------------------------------------------------ steps
    def test_overlap(self):
        self._lease()
        other = self._lease(activate=False, partner_id=self.tenant2.id, date_start=date(2026, 12, 31), date_end=False)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            other.action_activate()
        other.date_start = date(2027, 1, 1)
        other.action_activate()
        self.assertEqual(other.state, "active")

    def test_status_of_the_unit(self):
        self._lease()
        status = lambda day: self._status_on(day)
        self.assertEqual([status("2025-12-01"), status("2026-05-01"), status("2026-11-15"), status("2027-01-01")], ["reserved", "let", "ending", "empty"])
        with self._on("2026-05-01"):
            self.env.invalidate_all()  # another day is another request
            self.assertIn(self.flat2, self.env["rental.unit"].search([("state", "=", "empty")]))
            self.assertNotIn(self.flat, self.env["rental.unit"].search([("state", "in", ["empty", "reserved"])]))

    def _status_on(self, day):
        with self._on(day):
            self.flat.invalidate_recordset(["state", "lease_id", "partner_id"])
            return self.flat.state

    def test_notice(self):
        lease = self._lease(date_end=False)
        with self._on("2026-03-02"):
            lease.action_bill()
            wizard = self.env["rental.renew"].with_user(self.user).create({"lease_id": lease.id, "kind": "notice"})
            self.assertEqual(str(wizard.date_end), "2026-04-30")
            wizard.date_end = date(2026, 3, 20)
            wizard.action_confirm()
        self.assertEqual((str(lease.date_end), str(lease.notice_on), lease.state), ("2026-03-20", "2026-03-02", "active"))
        self.assertTrue(lease.activity_ids)  # March was billed in full: the rest has to be credited
        with self._on("2026-03-21"):
            self.env["rental.lease"]._cron_daily()
        self.assertEqual((lease.state, len(lease.period_ids)), ("ended", 3))

    def test_last_day_moved_out_again(self):
        lease = self._lease(date_end=date(2026, 3, 20))
        with self._on("2026-03-01"):
            lease.action_bill()
            lease._end_on(date(2026, 4, 30))
            lease.action_bill()
        march = lease.period_ids.filtered(lambda p: p.date_from.month == 3).sorted("date_from")
        self.assertEqual([(str(p.date_from), str(p.date_to), round(p.rent, 2)) for p in march], [("2026-03-01", "2026-03-20", 645.16), ("2026-03-21", "2026-03-31", 354.84)])
        with self._on("2026-03-02"), self.assertRaises(UserError):
            lease.action_bill()

    def test_one_bad_lease_does_not_stop_the_others(self):
        bad, good = self._lease(), self._lease(unit_id=self.flat2.id, partner_id=self.tenant2.id)
        origin = type(self.env["rental.lease"])._make_invoice

        def fail(lease, *args):
            if lease == bad:
                raise UserError("No sales journal")
            return origin(lease, *args)
        with self._on("2026-01-01"), patch.object(type(self.env["rental.lease"]), "_make_invoice", fail), mute_logger("odoo.addons.scidecs_property_rental.models.rental_lease"):
            self.env["rental.lease"]._cron_daily()
            self.env["rental.lease"]._cron_daily()
        self.assertEqual((len(bad.period_ids), len(good.period_ids), len(bad.activity_ids)), (0, 1, 1))

    def test_ended_lease_can_be_billed_again(self):
        lease = self._lease(date_end=date(2026, 1, 31))
        with self._on("2026-02-02"):
            self.env["rental.lease"]._cron_daily()
            self.assertEqual(lease.state, "ended")
            lease.period_ids.invoice_id.button_cancel()
            lease.action_bill()
        self.assertTrue(lease.period_ids.billed)

    def test_renewal_keeps_the_year_that_is_full(self):
        lease = self._lease(date_start=date(2026, 1, 16), date_end=date(2027, 1, 15), increase=10)
        wizard = self.env["rental.renew"].with_user(self.user).create({"lease_id": lease.id, "kind": "renew"})
        self.assertEqual((str(wizard.date_start), wizard.rent), ("2027-01-16", 1100))

    def test_archive_and_move(self):
        self._lease()
        for record in (self.flat, self.house):
            with self.assertRaises(ValidationError):
                record.with_user(self.user).active = False
        other = self.env["res.company"].create({"name": "Second Landlord"})
        far = self.env["rental.property"].create({"name": "Far House", "company_id": other.id})
        with self.assertRaises(ValidationError):
            self.flat.property_id = far
        with self.assertRaises(AccessError):
            self.flat.with_user(self.user).write({"company_id": other.id})

    def test_deposit_lines_are_final_for_a_user(self):
        lease, other = self._lease(), self._lease(unit_id=self.flat2.id)
        line = self.env["rental.deposit"].with_user(self.user).create({"lease_id": lease.id, "amount": 500})
        with self.assertRaises(UserError):
            line.amount = 1
        with self.assertRaises(AccessError):
            line.with_user(self.manager).lease_id = other
        line.with_user(self.manager).amount = 450
        self.assertEqual(lease.deposit_balance, 450)

    def test_renewal_window_of_another_company(self):
        lease = self._lease()
        other = self.env["res.company"].create({"name": "Second Landlord"})
        stranger = self._user("spy", "scidecs_property_rental.group_rental_user", companies=other)
        with self.assertRaises(AccessError):
            self.env["rental.renew"].with_user(stranger).create({"lease_id": lease.id, "kind": "renew"})
        with self.assertRaises(AccessError):
            self.env["rental.renew"].with_user(stranger).new({"lease_id": lease.id, "kind": "renew"}).rent

    def test_last_part_month_is_billed_before_the_end(self):
        lease = self._lease(date_end=date(2026, 1, 10))
        with self._on("2026-02-15"):
            self.env["rental.lease"]._cron_daily()
        self.assertEqual((lease.state, lease.period_ids.rent), ("ended", 322.58))

    def test_renew(self):
        lease = self._lease(increase=5, charge_ids=[Command.create({"product_id": self.water.id, "amount": 50})])
        self.env["rental.deposit"].with_user(self.user).create({"lease_id": lease.id, "amount": 2000})
        wizard = self.env["rental.renew"].with_user(self.user).create({"lease_id": lease.id, "kind": "renew"})
        self.assertEqual((str(wizard.date_start), str(wizard.date_end), wizard.rent), ("2027-01-01", "2027-12-31", 1050))
        new = self.env["rental.lease"].browse(wizard.action_confirm()["res_id"])
        self.assertEqual((new.state, new.previous_id, new.rent, new.charge_ids.amount), ("active", lease, 1050, 50))
        self.assertEqual((lease.deposit_balance, new.deposit_balance), (0, 2000))
        with self.assertRaises(UserError):
            lease.action_renew()

    def test_renew_an_open_ended_lease(self):
        lease = self._lease(date_end=False)
        with self._on("2026-05-10"):
            wizard = self.env["rental.renew"].with_user(self.user).create({"lease_id": lease.id, "kind": "renew", "rent": 1200})
            new = self.env["rental.lease"].browse(wizard.action_confirm()["res_id"])
        self.assertEqual((str(lease.date_end), str(new.date_start), lease.notice_on), ("2026-05-31", "2026-06-01", False))

    def test_deposit(self):
        lease = self._lease()
        Deposit = self.env["rental.deposit"].with_user(self.user)
        Deposit.create({"lease_id": lease.id, "amount": 500})
        for vals in ({"kind": "returned", "amount": 501}, {"kind": "deducted", "amount": 10}, {"amount": 0}, {"amount": -5}):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                Deposit.create(dict({"lease_id": lease.id}, **vals))
        Deposit.create({"lease_id": lease.id, "kind": "deducted", "amount": 120, "name": "Broken window"})
        self.assertEqual(lease.deposit_balance, 380)
        with self.assertRaises(UserError):
            lease.action_cancel()
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            lease.deposit_ids[0].with_user(self.manager).unlink()

    def test_reminder(self):
        lease = self._lease()
        with self._on("2026-10-01"):
            self.env["rental.lease"]._cron_daily()
            self.assertFalse(lease.activity_ids)
        with self._on("2026-11-10"):
            self.env["rental.lease"]._cron_daily()
            self.env["rental.lease"]._cron_daily()
        self.assertEqual((len(lease.activity_ids), lease.activity_ids.user_id), (1, self.user))

    # ------------------------------------------------------------------ rights
    def test_what_nobody_types(self):
        lease = self._lease()
        for user in (self.user, self.manager):
            for vals in ({"state": "ended"}, {"deposit_balance": 5}, {"previous_id": lease.id}):
                with self.assertRaises(AccessError):
                    lease.with_user(user).write(vals)
            for vals in ({"rent": 1}, {"date_end": False}, {"unit_id": self.flat2.id}, {"partner_id": self.tenant2.id}):
                with self.assertRaises(UserError):
                    lease.with_user(user).write(vals)
            with self.assertRaises(AccessError):
                self.env["rental.period"].with_user(user).create({"lease_id": lease.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31), "rent": 1})
        hidden = self.env["rental.lease"].with_user(self.user).with_context(default_state="active").create(
            {"unit_id": self.flat.id, "partner_id": self.tenant2.id, "rent": 5})
        self.assertEqual(hidden.state, "draft")

    def test_rights(self):
        lease = self._lease()
        for record in (lease, self.flat, self.house):
            with self.assertRaises(AccessError):
                record.with_user(self.outsider).read(["display_name"])
        with self.assertRaises(AccessError):
            self.env["rental.roll"].with_user(self.outsider).get_data()
        with self.assertRaises(UserError):
            lease.with_user(self.manager).unlink()
        other = self.env["res.company"].create({"name": "Second Landlord"})
        stranger = self._user("stranger", "scidecs_property_rental.group_rental_manager", companies=other)
        self.assertFalse(self.env["rental.lease"].with_user(stranger).search([]))
        self.assertFalse(self.env["rental.roll"].with_user(stranger).get_data(2026)["groups"])

    def test_form_of_a_user(self):
        with Form(self.env["rental.lease"].with_user(self.user).with_context(default_unit_id=self.flat.id, default_rent=900)) as form:
            form.partner_id = self.tenant
            form.date_start = "2026-01-01"
            with form.charge_ids.new() as charge:
                charge.product_id = self.water
                charge.amount = 20
        lease = form.record if hasattr(form, "record") else self.env["rental.lease"].search([("unit_id", "=", self.flat.id)], limit=1)
        self.assertRegex(lease.name, r"^L/\d{4}/\d{4}$")
        self.assertEqual((lease.rent, lease.charge_ids.tax_ids), (900, self.tax))

    def test_bad_input(self):
        for vals in ({"date_end": date(2025, 1, 1)}, {"rent": -1}, {"increase": 500}, {"days_to_pay": -1}):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self._lease(activate=False, **vals)
        with self.assertRaises(UserError):
            self._lease(rent=0)

    def test_summary(self):
        lease = self._lease(increase=5, deposit=2000)
        html, _kind = self.env["ir.actions.report"].with_user(self.user)._render_qweb_html("scidecs_property_rental.action_report_lease", lease.ids)
        page = html.decode() if isinstance(html, bytes) else html
        for text in ("Marta Lind", "Lake House, 1A", "does not replace the signed contract"):
            self.assertIn(text, page)
