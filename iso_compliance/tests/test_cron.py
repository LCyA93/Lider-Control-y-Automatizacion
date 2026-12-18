# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestCron(TestIsoComplianceCommon):

    def test_capa_effectiveness_cron_schedules_activity(self):
        ncr = self.env['iso.ncr'].create({'description': 'Defect', 'responsible_id': self.user_auditor.id})
        capa = self.env['iso.capa'].create({
            'ncr_id': ncr.id,
            'description': 'fix',
            'responsible_id': self.user_auditor.id,
        })
        capa.action_start()
        capa.action_mark_implemented()
        # force the check date into the past so the cron picks it up
        capa.effectiveness_check_date = fields.Date.today() - timedelta(days=1)

        before = self.env['mail.activity'].search_count([
            ('res_model', '=', 'iso.capa'), ('res_id', '=', capa.id),
        ])
        self.env['iso.capa']._cron_check_effectiveness_due()
        after = self.env['mail.activity'].search_count([
            ('res_model', '=', 'iso.capa'), ('res_id', '=', capa.id),
        ])
        self.assertGreater(after, before)

        # running it again should not duplicate the activity
        self.env['iso.capa']._cron_check_effectiveness_due()
        after_second = self.env['mail.activity'].search_count([
            ('res_model', '=', 'iso.capa'), ('res_id', '=', capa.id),
        ])
        self.assertEqual(after, after_second)

    def test_document_review_cron_schedules_activity(self):
        doc = self.env['iso.document'].create({
            'name': 'Old Policy',
            'category': 'policy',
            'reviewer_id': self.user_auditor.id,
            'responsible_id': self.user_auditor.id,
        })
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        doc.review_date = fields.Date.today() - timedelta(days=1)

        self.env['iso.document']._cron_check_review_due()
        count = self.env['mail.activity'].search_count([
            ('res_model', '=', 'iso.document'), ('res_id', '=', doc.id),
        ])
        self.assertGreaterEqual(count, 1)

    def test_complaint_sla_breach_cron_schedules_activity(self):
        complaint = self.env['iso.complaint'].create({
            'partner_id': self.partner.id,
            'subject': 'Overdue complaint',
            'responsible_id': self.user_auditor.id,
        })
        complaint.response_due_date = fields.Datetime.now() - timedelta(hours=1)

        self.env['iso.complaint']._cron_check_sla_breach()
        count = self.env['mail.activity'].search_count([
            ('res_model', '=', 'iso.complaint'), ('res_id', '=', complaint.id),
        ])
        self.assertGreaterEqual(count, 1)

    def test_equipment_calibration_cron_schedules_activity(self):
        equipment = self.env['iso.equipment'].create({
            'name': 'Overdue Gauge',
            'responsible_id': self.user_auditor.id,
        })
        self.env['iso.equipment.calibration'].create({
            'equipment_id': equipment.id,
            'result': 'pass',
            'date': fields.Date.today() - timedelta(days=1000),
        })

        self.env['iso.equipment']._cron_check_calibration_due()
        count = self.env['mail.activity'].search_count([
            ('res_model', '=', 'iso.equipment'), ('res_id', '=', equipment.id),
        ])
        self.assertGreaterEqual(count, 1)

    def test_weekly_digest_does_not_error_without_smtp(self):
        # Should not raise even though no outgoing mail server is configured in tests
        self.env['iso.ncr']._cron_send_weekly_digest()
