# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestRecordLock(TestIsoComplianceCommon):

    def _closed_ncr(self):
        ncr = self.env['iso.ncr'].create({'description': 'Scratched housing', 'root_cause': 'Worn fixture'})
        ncr.action_start_investigation()
        ncr.action_close()  # no CAPA -> closable directly
        self.assertEqual(ncr.state, 'closed')
        return ncr

    def _closed_capa(self):
        ncr = self.env['iso.ncr'].create({'description': 'Defect'})
        capa = self.env['iso.capa'].create({'ncr_id': ncr.id, 'description': 'Replace fixture'})
        capa.action_start()
        capa.action_mark_implemented()
        capa.action_verify_effective()
        self.assertEqual(capa.state, 'closed')
        return capa

    def _done_audit(self):
        audit = self.env['iso.audit'].create({'template_id': self.template.id})
        audit.action_load_template()
        audit.line_ids.write({'result': 'compliant'})
        audit.line_ids[:1].write({'result': 'non_conformity', 'notes': 'No records'})
        audit.action_confirm()
        audit.action_start()
        audit.action_done()
        self.assertEqual(audit.state, 'done')
        return audit

    def _approved_doc(self, name='Calibration SOP'):
        doc = self.env['iso.document'].create({
            'name': name, 'category': 'sop', 'reviewer_id': self.user_auditor.id,
        })
        doc.current_version_id.write({'attachment': b'djE=', 'attachment_filename': 'v1.pdf'})
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        return doc

    def _disable_lock(self):
        self.env['ir.config_parameter'].sudo().set_param('iso_compliance.disable_record_lock', 'True')

    # ------------------------------------------------------------------ NCR

    def test_closed_ncr_content_is_locked(self):
        ncr = self._closed_ncr()
        self.assertTrue(ncr.iso_is_locked)
        with self.assertRaises(UserError):
            ncr.write({'root_cause': 'Something else'})
        with self.assertRaises(UserError):
            ncr.write({'severity': 'critical'})
        self.assertEqual(ncr.root_cause, 'Worn fixture')

    def test_closed_ncr_accepts_unchanged_values_and_admin_fields(self):
        ncr = self._closed_ncr()
        # an import/integration re-writing identical values must not be rejected
        ncr.write({'root_cause': 'Worn fixture', 'severity': 'minor', 'date_detected': ncr.date_detected})
        # ownership and deadlines are administration, not record content
        ncr.write({'responsible_id': self.user_manager.id, 'deadline_date': fields.Date.today()})
        ncr.message_post(body='Filed with the customer file.')
        self.assertEqual(ncr.responsible_id, self.user_manager)

    def test_reopened_ncr_is_editable_and_logged(self):
        ncr = self._closed_ncr()
        messages_before = len(ncr.message_ids)
        ncr.action_reopen()
        self.assertEqual(ncr.state, 'investigating')
        self.assertFalse(ncr.iso_is_locked)
        ncr.write({'root_cause': 'Fixture past its service life'})
        self.assertGreater(len(ncr.message_ids), messages_before)

    def test_closed_ncr_cannot_be_deleted(self):
        ncr = self._closed_ncr()
        with self.assertRaises(UserError):
            ncr.unlink()

    def test_lock_can_be_disabled_in_settings(self):
        ncr = self._closed_ncr()
        self._disable_lock()
        ncr.invalidate_recordset(['iso_is_locked'])
        self.assertFalse(ncr.iso_is_locked)
        ncr.write({'root_cause': 'Edited in place'})
        self.assertEqual(ncr.root_cause, 'Edited in place')

    def test_settings_toggle_round_trips(self):
        settings = self.env['res.config.settings'].create({'iso_disable_record_lock': True})
        settings.execute()
        self.assertFalse(self.env['iso.ncr']._iso_lock_enabled())
        settings = self.env['res.config.settings'].create({'iso_disable_record_lock': False})
        settings.execute()
        self.assertTrue(self.env['iso.ncr']._iso_lock_enabled())

    # ----------------------------------------------------------------- CAPA

    def test_closed_capa_is_locked_and_reopen_is_manager_only(self):
        capa = self._closed_capa()
        with self.assertRaises(UserError):
            capa.write({'description': 'Rewritten after the fact'})
        with self.assertRaises(UserError):
            capa.with_user(self.user_auditor).action_reopen()
        self.assertEqual(capa.state, 'closed')

        capa.with_user(self.user_manager).action_reopen()
        self.assertEqual(capa.state, 'in_progress')
        self.assertFalse(capa.effectiveness_verified)
        capa.write({'description': 'Replace fixture and add a service interval'})

    # ---------------------------------------------------------------- Audit

    def test_done_audit_checklist_is_locked(self):
        audit = self._done_audit()
        line = audit.line_ids[:1]
        with self.assertRaises(UserError):
            line.write({'result': 'compliant'})
        with self.assertRaises(UserError):
            audit.write({'line_ids': [(1, line.id, {'notes': 'changed'})]})
        with self.assertRaises(UserError):
            self.env['iso.audit.line'].create({'audit_id': audit.id, 'question': 'Added later?'})
        with self.assertRaises(UserError):
            line.unlink()
        with self.assertRaises(UserError):
            audit.write({'scope': 'Different scope'})
        with self.assertRaises(UserError):
            audit.action_load_template()

    def test_done_audit_still_allows_follow_up(self):
        audit = self._done_audit()
        line = audit.line_ids.filtered(lambda l: l.result == 'non_conformity')
        # NCRs are commonly raised right after the closing meeting
        line.action_generate_ncr()
        self.assertTrue(line.ncr_id)
        attachment = self.env['ir.attachment'].create({'name': 'photo.png', 'datas': b'aGk='})
        line.write({'attachment_ids': [(4, attachment.id)]})
        self.assertIn(attachment, line.attachment_ids)
        audit.write({'programme_id': self.env['iso.audit.programme'].create({'name': 'P'}).id})

    def test_done_audit_reopen(self):
        audit = self._done_audit()
        with self.assertRaises(UserError):
            audit.with_user(self.user_auditor).action_reopen()
        audit.with_user(self.user_manager).action_reopen()
        self.assertEqual(audit.state, 'in_progress')
        audit.line_ids[:1].write({'result': 'compliant'})

    # ----------------------------------------------------- Management review

    def test_closed_management_review_is_locked(self):
        review = self.env['iso.management.review'].create({})
        review.action_hold()
        review.write({'minutes': 'Agreed actions.'})
        review.action_close()
        with self.assertRaises(UserError):
            review.write({'minutes': 'Rewritten'})
        # KPIs move after the meeting; the snapshot taken at the meeting must not follow them
        self.env['iso.ncr'].create({'description': 'Raised after the review'})
        with self.assertRaises(UserError):
            review.action_pull_snapshot()
        review.write({'next_review_date': fields.Date.today() + timedelta(days=180)})
        review.action_reset_draft()
        review.write({'minutes': 'Corrected'})

    # ------------------------------------------------------------- Documents

    def test_approved_document_is_locked(self):
        doc = self._approved_doc()
        with self.assertRaises(UserError):
            doc.write({'name': 'Renamed'})
        with self.assertRaises(UserError):
            doc.current_version_id.write({'attachment': b'djI='})
        with self.assertRaises(UserError):
            doc.current_version_id.unlink()
        with self.assertRaises(UserError):
            doc.unlink()
        # the review date may still be moved by the owner
        doc.write({'review_date': fields.Date.today() + timedelta(days=30)})

    def test_revision_keeps_approved_version_in_force(self):
        doc = self._approved_doc()
        v1 = doc.current_version_id
        self.assertEqual(v1.state, 'effective')
        self.assertEqual(doc.effective_version_id, v1)

        doc.action_new_version()
        v2 = doc.current_version_id
        self.assertNotEqual(v1, v2)
        self.assertEqual(v2.state, 'draft')
        self.assertEqual(doc.effective_version_id, v1, 'v1 must stay in force during the revision')
        self.assertEqual(v2.attachment, v1.attachment, 'the approved file is carried forward')
        self.assertEqual(v2.attachment_filename, 'v1.pdf')

        # the draft revision is editable, the doc can be renamed as part of it
        v2.write({'change_notes': 'Added torque values', 'attachment': b'djI='})
        doc.write({'name': 'Calibration SOP (rev 2)'})

        # readers acknowledge the version in force, not the draft
        doc.with_user(self.user_basic).action_acknowledge()
        self.assertEqual(doc.ack_ids.version_id, v1)

        # a document under revision still carries a live version: not deletable
        with self.assertRaises(UserError):
            doc.unlink()

        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        self.assertEqual(v2.state, 'effective')
        self.assertEqual(v1.state, 'superseded')
        self.assertEqual(doc.effective_version_id, v2)
        with self.assertRaises(UserError):
            v1.write({'change_notes': 'history rewrite'})

    def test_obsolete_document_has_no_effective_version(self):
        doc = self._approved_doc()
        doc.action_obsolete()
        self.assertFalse(doc.effective_version_id)
        self.assertEqual(doc.version_ids.mapped('state'), ['superseded'])
        # re-issuing: reset to draft and approve again makes the latest version effective
        doc.action_reset_draft()
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        self.assertEqual(doc.effective_version_id, doc.current_version_id)

    def test_never_approved_document_can_still_be_acknowledged(self):
        doc = self.env['iso.document'].create({'name': 'Draft form', 'category': 'form'})
        self.assertFalse(doc.effective_version_id)
        doc.action_acknowledge()
        self.assertEqual(doc.ack_ids.version_id, doc.current_version_id)

    # ------------------------------------------------------------- Objectives

    def test_objective_lower_is_better(self):
        objective = self.env['iso.objective'].create({
            'name': 'Defect rate', 'direction': 'minimize', 'target_value': 2.0, 'actual_value': 1.0,
        })
        self.assertAlmostEqual(objective.progress, 200.0)
        objective.actual_value = 4.0
        self.assertAlmostEqual(objective.progress, 50.0)
        objective.actual_value = 0.0
        self.assertAlmostEqual(objective.progress, 100.0)

    def test_objective_default_direction_keeps_previous_behaviour(self):
        objective = self.env['iso.objective'].create({
            'name': 'On-time delivery', 'target_value': 95.0, 'actual_value': 76.0,
        })
        self.assertEqual(objective.direction, 'maximize')
        self.assertAlmostEqual(objective.progress, 80.0)

    # -------------------------------------------------------------- Reminders

    def _pending_capa(self):
        ncr = self.env['iso.ncr'].create({'description': 'Defect'})
        capa = self.env['iso.capa'].create({
            'ncr_id': ncr.id, 'description': 'fix', 'responsible_id': self.user_auditor.id,
        })
        capa.action_start()
        capa.action_mark_implemented()
        capa.effectiveness_check_date = fields.Date.today() - timedelta(days=1)
        return capa

    def _capa_activities(self, capa):
        return self.env['mail.activity'].search([('res_model', '=', 'iso.capa'), ('res_id', '=', capa.id)])

    def test_unrelated_todo_does_not_suppress_reminder(self):
        capa = self._pending_capa()
        capa.activity_schedule('mail.mail_activity_data_todo', summary='Order new fixture',
                               user_id=self.user_auditor.id)
        self.env['iso.capa']._cron_check_effectiveness_due()
        reminder_type = self.env.ref('iso_compliance.mail_activity_type_capa_effectiveness')
        self.assertEqual(len(self._capa_activities(capa).filtered(
            lambda a: a.activity_type_id == reminder_type)), 1)
        self.env['iso.capa']._cron_check_effectiveness_due()
        self.assertEqual(len(self._capa_activities(capa)), 2, 'no duplicate on the next run')

    def test_reminder_sent_before_upgrade_is_not_duplicated(self):
        capa = self._pending_capa()
        # what the pre-1.4 cron left behind: a plain To-Do with the reminder summary
        capa.activity_schedule('mail.mail_activity_data_todo', summary='Verify CAPA effectiveness',
                               user_id=self.user_auditor.id)
        self.env['iso.capa']._cron_check_effectiveness_due()
        self.assertEqual(len(self._capa_activities(capa)), 1)

    def test_changing_effectiveness_days_updates_open_capas_only(self):
        capa_open = self._pending_capa()
        capa_open.invalidate_recordset(['effectiveness_check_date'])
        capa_closed = self._closed_capa()
        closed_date = capa_closed.effectiveness_check_date
        self.env['res.config.settings'].create({'iso_capa_effectiveness_days': 10}).execute()
        self.assertEqual(capa_open.effectiveness_check_date, capa_open.date_implemented + timedelta(days=10))
        self.assertEqual(capa_closed.effectiveness_check_date, closed_date)

    # ------------------------------------------------------------------ Misc

    def test_related_record_only_offers_installed_models(self):
        offered = {opt[0] for opt in self.env['iso.ncr'].fields_get(['related_record'])['related_record']['selection']}
        self.assertTrue(all(model in self.env for model in offered))
        # the field definition itself stays a plain list, so selection_add keeps working
        self.assertIsInstance(self.env['iso.ncr']._fields['related_record'].selection, list)
