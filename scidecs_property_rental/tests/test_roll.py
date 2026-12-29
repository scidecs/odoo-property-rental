# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests import HttpCase, TransactionCase, tagged

from ..models.compat import ODOO_MAJOR
from .common import RentalMixin


@tagged("post_install", "-at_install")
class TestRentRoll(RentalMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._set_up_rental()

    def _row(self, unit, **kw):
        data = self.env["rental.roll"].with_user(self.user).get_data(2026, **kw)
        return next(row for group in data["groups"] for row in group["rows"] if row["id"] == unit.id), data

    def test_one_year(self):
        lease = self._lease(date_start=date(2026, 2, 1), date_end=date(2026, 9, 30), post_invoices=True)
        with self._on("2026-01-30"):
            lease._bill(date(2026, 3, 31))
        self.env.invalidate_all()
        with self._on("2026-04-10"):
            row, data = self._row(self.flat)
            self.assertEqual([cell["status"] for cell in row["cells"]],
                             ["empty", "late", "late", "due"] + ["planned"] * 5 + ["empty"] * 3)
            self.assertEqual([cell["month"] for cell in row["cells"] if cell.get("ends")], [9])
            self.assertEqual((data["stats"]["units"] >= 2, data["stats"]["late"], data["month"]), (True, 1, 4))
            self.assertIn("2,000.00", data["stats"]["late_amount"][0])
            self.assertEqual(row["cells"][1]["invoice_id"], lease.period_ids.filtered(lambda p: p.date_from == date(2026, 2, 1)).invoice_id.id)
            empty, _data = self._row(self.flat2)
        self.assertEqual({cell["status"] for cell in empty["cells"]}, {"empty"})

    def test_quarter_fills_three_months(self):
        lease = self._lease(interval="3")
        with self._on("2026-01-02"):
            lease.action_bill()
            row, _data = self._row(self.flat)
        self.assertEqual([cell["status"] for cell in row["cells"][:4]], ["draft"] * 3 + ["planned"])

    def test_part_month_without_invoice_and_months_before(self):
        lease = self._lease(date_end=date(2026, 3, 20), bill_from=date(2026, 3, 1))
        with self._on("2026-03-02"):
            lease.action_bill()
            lease._end_on(date(2026, 4, 15))
        self.env.invalidate_all()
        with self._on("2026-03-25"):
            row, _data = self._row(self.flat)
        self.assertEqual([cell["status"] for cell in row["cells"][:5]], ["before", "before", "due", "planned", "empty"])
        self.assertIn("354.84", row["cells"][2]["text"])
        self.assertIn("500.00", row["cells"][3]["text"])

    def test_two_leases_in_one_month(self):
        self._lease(date_end=date(2026, 5, 10))
        self._lease(date_start=date(2026, 5, 20), partner_id=self.tenant2.id)
        with self._on("2026-01-01"):
            row, _data = self._row(self.flat)
        self.assertEqual([cell["status"] for cell in row["cells"][3:7]], ["due" if m < 1 else "planned" for m in (1, 2, 3, 4)])

    def test_filters_and_bad_values(self):
        other = self.env["rental.property"].create({"name": "Hill House", "unit_ids": [(0, 0, {"name": "1"})]})
        Roll = self.env["rental.roll"].with_user(self.user)
        self.assertEqual([group["name"] for group in Roll.get_data(2026, other.id)["groups"]], ["Hill House"])
        for year in ("2026", None, True, 99999):
            self.assertTrue(1990 <= Roll.get_data(year)["year"] <= 2100)
        self.assertTrue(Roll.get_data(2026, "x")["groups"])


@tagged("post_install", "-at_install")
class TestRentRollScreen(RentalMixin, HttpCase):

    def test_click_on_a_month(self):
        self._set_up_rental()
        self._lease(date_start=date(2020, 1, 1), date_end=False, bill_from=date(2100, 1, 1))
        path = "/odoo/action-scidecs_property_rental.action_rental_roll" if ODOO_MAJOR >= 18 else "/web#action=scidecs_property_rental.action_rental_roll"
        code = """
            const wait = async (check) => { for (let i = 0; i < 150; i++) { const el = check(); if (el) { return el; }
                await new Promise((done) => setTimeout(done, 100)); } throw new Error("roll: timeout " + check); };
            const row = () => [...document.querySelectorAll(".o_rent_roll_table tr")].find((el) => el.textContent.includes("Marta Lind"));
            (async () => {
                await wait(() => row() && row().querySelectorAll(".o_rent_roll_cell").length === 12);
                row().querySelector(".o_rent_roll_cell").click();
                await wait(() => document.querySelector(".o_form_view .o_field_widget[name=rent]"));
                console.log("test successful");
            })().catch((error) => console.error(error.message));
        """
        self.browser_js(path, code, ready="Boolean(document.querySelector('.o_rent_roll_table'))", login="rental_user", timeout=120)
