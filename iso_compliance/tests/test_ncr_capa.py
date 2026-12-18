# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestNcrCapa(TestIsoComplianceCommon):

    def _create_ncr(self, **vals):
        defaults = {'description': 'Test non-conformance'}
        defaults.update(vals)
        return self.env['iso.ncr'].create(defaults)

    def test_ncr_sequence_and_defaults(self):
        ncr = self._create_ncr()
        self.assertTrue(ncr.name.startswith('NCR/'))
        self.assertEqual(ncr.state, 'open')
        self.assertEqual(ncr.severity, 'minor')
        self.assertEqual(ncr.currency_id, self.env.company.currency_id)

    def test_ncr_capa_full_lifecycle(self):
        ncr = self._create_ncr(cost_estimate=1000.0)
        ncr.responsible_id = self.user_auditor

        # cannot mark action planned without a CAPA
        with self.assertRaises(UserError):
            ncr.action_mark_action_planned()

        ncr.action_start_investigation()
        self.assertEqual(ncr.state, 'investigating')

        capa_action = ncr.action_create_capa()
        capa = self.env['iso.capa'].browse(capa_action['res_id'])
        self.assertEqual(capa.ncr_id, ncr)
        self.assertEqual(ncr.capa_count, 1)
        capa.description = 'Replace faulty component'
        capa.cost_estimate = 200.0

        ncr.action_mark_action_planned()
        self.assertEqual(ncr.state, 'action_planned')
        ncr.action_start_verification()
        self.assertEqual(ncr.state, 'verifying')

        # cannot close NCR while CAPA isn't closed
        with self.assertRaises(UserError):
            ncr.action_close()

        capa.action_start()
        capa.action_mark_implemented()
        self.assertEqual(capa.state, 'pending_verification')
        self.assertTrue(capa.effectiveness_check_date)
        self.assertEqual(capa.effectiveness_check_date, capa.date_implemented + timedelta(
            days=int(self.env['ir.config_parameter'].sudo().get_param(
                'iso_compliance.capa_effectiveness_days', default='30'))))

        capa.action_verify_effective()
        self.assertEqual(capa.state, 'closed')
        self.assertTrue(capa.effectiveness_verified)

        ncr.action_close()
        self.assertEqual(ncr.state, 'closed')

    def test_capa_verify_ineffective_reopens(self):
        ncr = self._create_ncr()
        capa = self.env['iso.capa'].create({'ncr_id': ncr.id, 'description': 'Fix it'})
        capa.action_start()
        capa.action_mark_implemented()
        capa.action_verify_ineffective()
        self.assertEqual(capa.state, 'in_progress')
        self.assertFalse(capa.effectiveness_verified)

    def test_five_whys_and_related_record(self):
        ncr = self._create_ncr()
        ncr.write({
            'five_why_1': 'Machine miscalibrated',
            'five_why_2': 'No calibration schedule',
            'root_cause': 'Missing calibration process',
        })
        self.assertEqual(ncr.five_why_1, 'Machine miscalibrated')

        # related_record is restricted to a fixed set of business documents (sale/purchase/stock/
        # mrp), none of which are dependencies of this module, so actually setting a live reference
        # is covered by the iso_compliance_sale_purchase / iso_compliance_stock_mrp bridge test
        # suites instead, where those models are actually installed.
        selection = dict(self.env['iso.ncr']._fields['related_record'].selection)
        self.assertEqual(
            set(selection.keys()),
            {'sale.order', 'purchase.order', 'stock.picking', 'mrp.production'},
        )

    def test_capa_effectiveness_verification_requires_manager(self):
        ncr = self._create_ncr()
        capa = self.env['iso.capa'].create({'ncr_id': ncr.id, 'description': 'Fix it'})
        capa.action_start()
        capa.action_mark_implemented()

        # an auditor has write access to CAPA but must not be able to self-verify
        # effectiveness - that sign-off is reserved for a Quality Manager
        with self.assertRaises(UserError):
            capa.with_user(self.user_auditor).action_verify_effective()
        self.assertEqual(capa.state, 'pending_verification')

        with self.assertRaises(UserError):
            capa.with_user(self.user_auditor).action_verify_ineffective()
        self.assertEqual(capa.state, 'pending_verification')

        capa.with_user(self.user_manager).action_verify_effective()
        self.assertEqual(capa.state, 'closed')

    def test_capa_action_create_task(self):
        ncr = self._create_ncr()
        capa = self.env['iso.capa'].create({'ncr_id': ncr.id, 'responsible_id': self.user_auditor.id})
        task_action = capa.action_create_task()
        task = self.env['project.task'].browse(task_action['res_id'])
        self.assertEqual(task.iso_capa_id, capa)
        self.assertEqual(capa.task_count, 1)
