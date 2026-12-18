# -*- coding: utf-8 -*-

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import TestIsoComplianceCommon

PASSWORD = 'Iso-Sign-2026!'


@tagged('post_install', '-at_install')
class TestAuditTrail(TestIsoComplianceCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_manager.password = PASSWORD
        cls.Trail = cls.env['iso.audit.trail']

    def _entries(self, record):
        return self.Trail.search([('res_model', '=', record._name), ('res_id', '=', record.id)], order='id')

    def _doc_pending_approval(self, name='Signed SOP'):
        doc = self.env['iso.document'].create({
            'name': name, 'category': 'sop', 'reviewer_id': self.user_auditor.id,
            'approver_id': self.user_manager.id,
        })
        doc.action_submit_review()
        doc.action_complete_review()
        return doc

    def _enable_esign(self):
        self.env['ir.config_parameter'].sudo().set_param('iso_compliance.esign_required', 'True')

    def _sign(self, action, password=PASSWORD, reason=None, user=None):
        wizard = self.env['iso.esign.wizard'].with_user(user or self.user_manager).browse(action['res_id'])
        if reason:
            wizard.reason = reason
        return wizard.with_context(password=password).action_sign()

    # ------------------------------------------------------------ audit trail

    def test_workflow_events_are_logged_without_esign(self):
        doc = self._doc_pending_approval()
        doc.with_user(self.user_manager).action_approve()
        entries = self._entries(doc)
        self.assertEqual(entries.mapped('event'), ['review', 'approve'])
        approve = entries[-1]
        self.assertEqual(approve.user_id, self.user_manager)
        self.assertEqual(approve.meaning, 'Approval')
        self.assertFalse(approve.signed)
        self.assertTrue(approve.content_hash and approve.entry_hash)
        self.assertEqual(doc.iso_trail_count, 2)

    def test_ncr_capa_audit_review_events(self):
        ncr = self.env['iso.ncr'].create({'description': 'Defect'})
        capa = self.env['iso.capa'].create({'ncr_id': ncr.id, 'description': 'Fix'})
        capa.action_start()
        capa.action_mark_implemented()
        capa.action_verify_effective()
        ncr.action_start_investigation()
        ncr.action_close()
        ncr.action_reopen()
        audit = self.env['iso.audit'].create({'template_id': self.template.id})
        audit.action_load_template()
        audit.line_ids.write({'result': 'compliant'})
        audit.action_confirm()
        audit.action_start()
        audit.action_done()
        review = self.env['iso.management.review'].create({})
        review.action_hold()
        review.action_close()
        self.assertEqual(self._entries(capa).mapped('event'), ['verify_effective'])
        self.assertEqual(self._entries(ncr).mapped('event'), ['close', 'reopen'])
        self.assertEqual(self._entries(audit).mapped('event'), ['complete'])
        self.assertEqual(self._entries(review).mapped('event'), ['close'])

    def test_trail_is_append_only(self):
        doc = self._doc_pending_approval()
        entry = self._entries(doc)[:1]
        with self.assertRaises(UserError):
            entry.write({'reason': 'edited'})
        with self.assertRaises(UserError):
            entry.unlink()
        with self.assertRaises(UserError):
            self.Trail.create({'res_model': 'iso.document', 'res_id': doc.id, 'event': 'approve'})

    def test_integrity_check_detects_database_tampering(self):
        doc = self._doc_pending_approval()
        doc.with_user(self.user_manager).action_approve()
        count, broken = self.Trail._verify_chain()
        self.assertFalse(broken)
        self.assertGreaterEqual(count, 2)
        result = self.Trail.action_verify_integrity()
        self.assertEqual(result['params']['type'], 'success')

        target = self._entries(doc)[-1]
        self.env.cr.execute("UPDATE iso_audit_trail SET user_name = 'Someone Else' WHERE id = %s", (target.id,))
        self.env.invalidate_all()
        _count, broken = self.Trail._verify_chain()
        self.assertEqual(broken, target)
        self.assertEqual(self.Trail.action_verify_integrity()['params']['type'], 'danger')

    def test_fingerprint_follows_content(self):
        ncr = self.env['iso.ncr'].create({'description': 'Defect', 'root_cause': 'A'})
        first = ncr._iso_content_fingerprint()
        self.assertEqual(first, ncr._iso_content_fingerprint())
        ncr.root_cause = 'B'
        self.assertNotEqual(first, ncr._iso_content_fingerprint())

    # ------------------------------------------------------------ e-signature

    def test_esign_off_by_default_keeps_one_click_workflow(self):
        doc = self._doc_pending_approval()
        self.assertIsNone(doc.with_user(self.user_manager).action_approve())
        self.assertEqual(doc.state, 'approved')

    def test_esign_requires_password_and_records_signature(self):
        doc = self._doc_pending_approval()
        self._enable_esign()
        action = doc.with_user(self.user_manager).action_approve()
        self.assertEqual(action['res_model'], 'iso.esign.wizard')
        self.assertEqual(doc.state, 'pending_approval', 'nothing happens before signing')

        self._sign(action, reason='Released for production')
        self.assertEqual(doc.state, 'approved')
        entry = self._entries(doc).filtered(lambda e: e.event == 'approve')
        self.assertTrue(entry.signed)
        self.assertEqual(entry.reason, 'Released for production')
        self.assertEqual(entry.user_name, self.user_manager.name)
        self.assertTrue(any('Electronically signed' in (m.body or '') for m in doc.message_ids))

    def test_wrong_password_is_recorded_and_not_applied(self):
        doc = self._doc_pending_approval()
        self._enable_esign()
        action = doc.with_user(self.user_manager).action_approve()
        result = self._sign(action, password='wrong')
        self.assertEqual(result['res_model'], 'iso.esign.wizard')
        wizard = self.env['iso.esign.wizard'].browse(action['res_id'])
        self.assertIn('Incorrect password', wizard.error_message)
        self.assertEqual(doc.state, 'pending_approval')
        failures = self.Trail.search([('event', '=', 'signature_failed'), ('user_id', '=', self.user_manager.id)])
        self.assertEqual(len(failures), 1)

    def test_signing_is_blocked_after_repeated_failures(self):
        doc = self._doc_pending_approval()
        self._enable_esign()
        action = doc.with_user(self.user_manager).action_approve()
        for _i in range(5):
            self._sign(action, password='wrong')
        with self.assertRaises(UserError):
            self._sign(action)  # even the right password is refused during the lockout
        self.assertEqual(doc.state, 'pending_approval')

    def test_review_step_is_signed_too(self):
        doc = self.env['iso.document'].create({
            'name': 'Review me', 'category': 'sop', 'reviewer_id': self.user_manager.id})
        doc.action_submit_review()
        self._enable_esign()
        action = doc.with_user(self.user_manager).action_complete_review()
        self.assertEqual(action['res_model'], 'iso.esign.wizard')
        self._sign(action)
        self.assertEqual(doc.state, 'pending_approval')
        self.assertTrue(self._entries(doc).filtered(lambda e: e.event == 'review').signed)

    def test_reason_required_for_reopen(self):
        self._enable_esign()
        ncr = self.env['iso.ncr'].create({'description': 'Defect'})
        ncr.action_start_investigation()
        close = ncr.with_user(self.user_manager).action_close()
        self._sign(close)
        self.assertEqual(ncr.state, 'closed')
        reopen = ncr.with_user(self.user_manager).action_reopen()
        with self.assertRaises(UserError):
            self._sign(reopen)
        self._sign(reopen, reason='Customer returned more units')
        self.assertEqual(ncr.state, 'investigating')

    def test_signature_cannot_be_forged_through_the_context(self):
        doc = self._doc_pending_approval()
        self._enable_esign()
        # what an RPC client could send: plain JSON values in the context
        for ctx in ({'iso_esign': True}, {'iso_esign': {'reason': 'x'}}, {'iso_esign_verified': True}):
            action = doc.with_user(self.user_manager).with_context(**ctx).action_approve()
            self.assertEqual(action['res_model'], 'iso.esign.wizard', ctx)
        self.assertEqual(doc.state, 'pending_approval')

    def test_lock_bypass_cannot_be_forged_through_the_context(self):
        ncr = self.env['iso.ncr'].create({'description': 'Defect', 'root_cause': 'A'})
        ncr.action_start_investigation()
        ncr.action_close()
        with self.assertRaises(UserError):
            ncr.with_context(iso_skip_lock=True).write({'root_cause': 'B'})

    def test_wizard_only_runs_declared_workflow_actions(self):
        doc = self._doc_pending_approval()
        Wizard = self.env['iso.esign.wizard']
        with self.assertRaises(UserError):
            Wizard.create({'res_model': 'iso.document', 'res_ids': '[%d]' % doc.id,
                           'method': 'unlink', 'event': 'approve'})
        with self.assertRaises(UserError):
            Wizard.create({'res_model': 'res.users', 'res_ids': '[1]',
                           'method': 'action_approve', 'event': 'approve'})
        # a legitimate wizard whose method is rewritten afterwards is refused at signing time
        self._enable_esign()
        action = doc.with_user(self.user_manager).action_approve()
        wizard = Wizard.browse(action['res_id'])
        wizard.write({'method': '_iso_log'})
        with self.assertRaises(UserError):
            self._sign(action)

    def test_reports_render_with_signature_history(self):
        doc = self._doc_pending_approval()
        doc.with_user(self.user_manager).action_approve()
        html = self.env['ir.actions.report']._render_qweb_html(
            'iso_compliance.report_iso_document_history', doc.ids)[0]
        self.assertIn(b'Approval & Signature History', html)
