# -*- coding: utf-8 -*-

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestAudit(TestIsoComplianceCommon):

    def test_load_template_and_workflow(self):
        audit = self.env['iso.audit'].create({
            'template_id': self.template.id,
            'audit_type': 'internal',
        })
        self.assertTrue(audit.name.startswith('AUD/'))
        self.assertEqual(audit.state, 'draft')

        audit.action_load_template()
        self.assertEqual(len(audit.line_ids), len(self.template.line_ids))

        audit.action_confirm()
        self.assertEqual(audit.state, 'scheduled')
        audit.action_start()
        self.assertEqual(audit.state, 'in_progress')

        # cannot close while lines unscored
        with self.assertRaises(UserError):
            audit.action_done()

        for line in audit.line_ids:
            line.result = 'compliant'
        audit.line_ids[0].result = 'non_conformity'
        audit.line_ids[0].notes = 'Missing evidence'

        audit.action_done()
        self.assertEqual(audit.state, 'done')
        self.assertAlmostEqual(audit.compliance_rate, (len(audit.line_ids) - 1) / len(audit.line_ids) * 100)
        self.assertEqual(audit.non_conformity_count, 1)

    def test_generate_ncr_from_non_conformity_line(self):
        audit = self.env['iso.audit'].create({'template_id': self.template.id})
        audit.action_load_template()
        line = audit.line_ids[0]
        line.result = 'non_conformity'

        action = line.action_generate_ncr()
        ncr = self.env['iso.ncr'].browse(action['res_id'])
        self.assertEqual(ncr.source, 'audit')
        self.assertEqual(ncr.audit_id, audit)
        self.assertEqual(line.ncr_id, ncr)
        self.assertEqual(audit.ncr_count, 1)

        # cannot generate twice for the same line
        with self.assertRaises(UserError):
            line.action_generate_ncr()

    def test_generate_ncr_requires_non_conformity_result(self):
        audit = self.env['iso.audit'].create({'template_id': self.template.id})
        audit.action_load_template()
        line = audit.line_ids[0]
        line.result = 'compliant'
        with self.assertRaises(UserError):
            line.action_generate_ncr()

    def test_audit_line_evidence_popup(self):
        audit = self.env['iso.audit'].create({'template_id': self.template.id})
        audit.action_load_template()
        line = audit.line_ids[0]
        action = line.action_open_evidence()
        self.assertEqual(action['res_model'], 'iso.audit.line')
        self.assertEqual(action['res_id'], line.id)

    def test_audit_programme_stats(self):
        programme = self.env['iso.audit.programme'].create({'name': 'Test Programme', 'year': 2026})
        audit = self.env['iso.audit'].create({
            'template_id': self.template.id,
            'programme_id': programme.id,
        })
        audit.action_load_template()
        self.assertEqual(programme.audit_count, 1)
        self.assertEqual(programme.completed_count, 0)

        audit.action_confirm()
        audit.action_start()
        for line in audit.line_ids:
            line.result = 'compliant'
        audit.action_done()

        self.assertEqual(programme.completed_count, 1)
        self.assertEqual(programme.completion_rate, 100.0)

        programme.action_activate()
        self.assertEqual(programme.state, 'active')
        programme.action_close()
        self.assertEqual(programme.state, 'closed')
