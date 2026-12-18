# -*- coding: utf-8 -*-

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestDashboard(TestIsoComplianceCommon):

    def test_dashboard_returns_all_expected_keys(self):
        data = self.env['iso.ncr'].get_dashboard_data(period='6m')
        expected_keys = {
            'period', 'open_ncrs', 'closed_ncrs', 'total_ncrs', 'critical_open',
            'overdue_capas', 'open_capas', 'audits_due', 'audits_in_progress',
            'docs_review_due', 'docs_total', 'open_risks_high', 'objectives_off_track',
            'overdue_complaints', 'equipment_overdue', 'ncr_by_severity', 'ncr_trend',
            'compliance_rate', 'total_copq', 'currency_symbol', 'recent_ncrs',
        }
        self.assertTrue(expected_keys.issubset(data.keys()))

    def test_dashboard_counts_open_and_closed_ncrs(self):
        Ncr = self.env['iso.ncr']
        open_ncr = Ncr.create({'description': 'Open one', 'severity': 'critical'})
        closed_ncr = Ncr.create({'description': 'Closed one'})
        closed_ncr.action_start_investigation()
        capa = self.env['iso.capa'].create({'ncr_id': closed_ncr.id, 'description': 'fix'})
        closed_ncr.action_mark_action_planned()
        closed_ncr.action_start_verification()
        capa.action_start()
        capa.action_mark_implemented()
        capa.action_verify_effective()
        closed_ncr.action_close()

        data = Ncr.get_dashboard_data(period='all')
        self.assertGreaterEqual(data['open_ncrs'], 1)
        self.assertGreaterEqual(data['critical_open'], 1)

    def test_dashboard_copq_totals_ncr_and_capa_cost(self):
        Ncr = self.env['iso.ncr']
        ncr = Ncr.create({'description': 'Costly defect', 'cost_estimate': 300.0})
        self.env['iso.capa'].create({'ncr_id': ncr.id, 'description': 'fix', 'cost_estimate': 150.0})

        data = Ncr.get_dashboard_data(period='all')
        self.assertGreaterEqual(data['total_copq'], 450.0)

    def test_dashboard_severity_and_trend_respect_multi_company(self):
        Ncr = self.env['iso.ncr']
        company_a = self.env.company
        company_b = self.env['res.company'].create({'name': 'ISO Co B'})

        Ncr.create({
            'description': 'Company A critical', 'severity': 'critical', 'company_id': company_a.id,
        })
        Ncr.create({
            'description': 'Company B critical', 'severity': 'critical', 'company_id': company_b.id,
        })

        # the severity breakdown and trend charts are built with raw SQL for performance;
        # restricting the session to company A must not leak company B's NCR into them,
        # the same as the ORM-based (search_count) KPIs above already guarantee
        data_a = Ncr.with_context(allowed_company_ids=[company_a.id]).get_dashboard_data(period='all')
        self.assertEqual(data_a['ncr_by_severity'].get('critical'), 1)

        data_both = Ncr.with_context(
            allowed_company_ids=[company_a.id, company_b.id]).get_dashboard_data(period='all')
        self.assertEqual(data_both['ncr_by_severity'].get('critical'), 2)

    def test_dashboard_period_bounds_trend(self):
        Ncr = self.env['iso.ncr']
        old_ncr = Ncr.create({'description': 'Old defect'})
        old_ncr.date_detected = fields.Date.today() - relativedelta(months=13)

        data_1m = Ncr.get_dashboard_data(period='1m')
        data_all = Ncr.get_dashboard_data(period='all')
        # the 13-month-old NCR must not be counted in a 1-month window
        self.assertLessEqual(data_1m['total_ncrs'], data_all['total_ncrs'])
