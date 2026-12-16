# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestSupplierComplaint(TestIsoComplianceCommon):

    def test_supplier_evaluation_overall_score(self):
        evaluation = self.env['iso.supplier.evaluation'].create({
            'partner_id': self.partner.id,
            'quality_score': 90,
            'delivery_score': 80,
            'responsiveness_score': 70,
        })
        self.assertAlmostEqual(evaluation.overall_score, 80.0)
        evaluation.action_complete()
        self.assertEqual(evaluation.state, 'done')

        self.assertEqual(self.partner.iso_evaluation_count, 1)
        self.assertAlmostEqual(self.partner.iso_average_score, 80.0)

    def test_supplier_evaluation_draft_excluded_from_average(self):
        self.env['iso.supplier.evaluation'].create({
            'partner_id': self.partner.id,
            'quality_score': 100, 'delivery_score': 100, 'responsiveness_score': 100,
        })
        # not completed -> excluded from the average
        self.assertEqual(self.partner.iso_evaluation_count, 0)
        self.assertEqual(self.partner.iso_average_score, 0.0)

    def test_complaint_sla_and_acknowledge(self):
        complaint = self.env['iso.complaint'].create({
            'partner_id': self.partner.id,
            'subject': 'Late delivery',
        })
        self.assertEqual(complaint.sla_hours, 48)
        self.assertEqual(complaint.response_due_date, complaint.date_received + timedelta(hours=48))
        self.assertEqual(complaint.state, 'new')

        complaint.action_acknowledge()
        self.assertEqual(complaint.state, 'acknowledged')
        self.assertTrue(complaint.date_responded)

    def test_complaint_escalate_to_ncr(self):
        complaint = self.env['iso.complaint'].create({
            'partner_id': self.partner.id,
            'subject': 'Product defect',
            'description': 'Cracked casing on arrival',
        })
        complaint.action_acknowledge()
        complaint.action_start_investigation()

        action = complaint.action_escalate_to_ncr()
        ncr = self.env['iso.ncr'].browse(action['res_id'])
        self.assertEqual(ncr.source, 'complaint')
        self.assertEqual(ncr.partner_id, self.partner)
        self.assertEqual(complaint.ncr_id, ncr)

        complaint.action_resolve()
        complaint.action_close()
        self.assertEqual(complaint.state, 'closed')

    def test_repeated_escalation_does_not_duplicate_ncr(self):
        complaint = self.env['iso.complaint'].create({
            'partner_id': self.partner.id,
            'subject': 'Product defect',
            'description': 'Cracked casing on arrival',
        })
        complaint.action_acknowledge()
        complaint.action_start_investigation()

        action = complaint.action_escalate_to_ncr()
        first_ncr_id = action['res_id']
        ncr_count_before = self.env['iso.ncr'].search_count([])

        # calling escalation again (e.g. a direct RPC bypassing the now-hidden button)
        # must reuse the existing NCR, not create a second one
        action_again = complaint.action_escalate_to_ncr()
        self.assertEqual(action_again['res_id'], first_ncr_id)
        self.assertEqual(complaint.ncr_id.id, first_ncr_id)
        self.assertEqual(self.env['iso.ncr'].search_count([]), ncr_count_before)

    def test_complaint_custom_sla_respected(self):
        complaint = self.env['iso.complaint'].create({
            'partner_id': self.partner.id,
            'subject': 'Custom SLA case',
            'sla_hours': 4,
        })
        self.assertEqual(complaint.response_due_date, complaint.date_received + timedelta(hours=4))
