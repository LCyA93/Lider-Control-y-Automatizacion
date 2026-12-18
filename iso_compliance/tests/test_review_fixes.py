# -*- coding: utf-8 -*-
"""Regression tests for issues found in the module review (19.0.2.3.0)."""

import re

from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestWorkflowIntegrity(TestIsoComplianceCommon):
    """A locked record can only enter or leave its locked state through its workflow
    actions (with their rights checks, e-signature and audit trail)."""

    def _closed_ncr(self):
        ncr = self.env['iso.ncr'].create({'description': 'Burr on flange'})
        ncr.action_close()
        self.assertEqual(ncr.state, 'closed')
        return ncr

    def test_closed_ncr_cannot_be_reopened_by_writing_state(self):
        ncr = self._closed_ncr()
        with self.assertRaises(UserError):
            ncr.with_user(self.user_basic).write({'state': 'investigating'})
        with self.assertRaises(UserError):
            ncr.with_user(self.user_basic).action_start_investigation()
        self.assertEqual(ncr.state, 'closed')
        ncr.action_reopen()
        self.assertEqual(ncr.state, 'investigating', 'the reopen action still works')
        self.assertIn('reopen', ncr._iso_trail_entries().mapped('event'))

    def test_capa_cannot_be_closed_by_writing_state(self):
        ncr = self.env['iso.ncr'].create({'description': 'Wrong torque'})
        capa = self.env['iso.capa'].create({'ncr_id': ncr.id, 'description': 'Retrain operators'})
        with self.assertRaises(UserError):
            capa.with_user(self.user_basic).write({'state': 'closed', 'effectiveness_verified': True})
        self.assertEqual(capa.state, 'draft')

    def test_capa_verification_needs_implementation(self):
        ncr = self.env['iso.ncr'].create({'description': 'Wrong torque'})
        capa = self.env['iso.capa'].create({'ncr_id': ncr.id, 'description': 'Retrain operators'})
        with self.assertRaises(UserError):
            capa.with_user(self.user_manager).action_verify_effective()
        capa.action_start()
        capa.action_mark_implemented()
        capa.with_user(self.user_manager).action_verify_effective()
        self.assertEqual(capa.state, 'closed')

    def test_done_audit_cannot_be_reset_or_cancelled(self):
        audit = self.env['iso.audit'].create({
            'line_ids': [(0, 0, {'question': 'Q?', 'result': 'compliant'})]})
        audit.action_confirm()
        audit.action_start()
        audit.action_done()
        for method in ('action_reset_draft', 'action_cancel'):
            with self.assertRaises(UserError):
                getattr(audit.with_user(self.user_auditor), method)()
        self.assertEqual(audit.state, 'done')

    def test_approved_document_cannot_be_unlocked_by_resubmitting(self):
        doc = self.env['iso.document'].create({'name': 'Calibration SOP', 'category': 'sop',
                                               'reviewer_id': self.user_auditor.id})
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        with self.assertRaises(UserError):
            doc.with_user(self.user_auditor).action_submit_review()
        with self.assertRaises(UserError):
            doc.with_user(self.user_auditor).write({'state': 'draft'})
        self.assertEqual(doc.state, 'approved')
        doc.action_new_version()
        self.assertEqual(doc.state, 'draft', 'revising stays the way to edit an approved document')

    def test_version_cannot_be_made_effective_by_writing_state(self):
        doc = self.env['iso.document'].create({'name': 'Draft SOP', 'category': 'sop'})
        with self.assertRaises(UserError):
            doc.current_version_id.with_user(self.user_auditor).write({'state': 'effective'})
        with self.assertRaises(UserError):
            self.env['iso.document.version'].with_user(self.user_auditor).create({
                'document_id': doc.id, 'version_number': '9.0', 'state': 'effective'})
        self.assertFalse(doc.effective_version_id)

    def test_disabled_lock_allows_direct_state_changes(self):
        """Opting out of record locking (e.g. to import historical records) lifts the guard."""
        self.env['ir.config_parameter'].sudo().set_param('iso_compliance.disable_record_lock', 'True')
        ncr = self.env['iso.ncr'].create({'description': 'Legacy NCR', 'state': 'closed'})
        ncr.write({'state': 'open'})
        self.assertEqual(ncr.state, 'open')

    def test_reopen_of_risk_objective_supplier_is_logged(self):
        risk = self.env['iso.risk'].create({'title': 'Single supplier'})
        risk.action_close()
        risk.action_reopen()
        objective = self.env['iso.objective'].create({'name': 'OTD 95%'})
        objective.action_start()
        objective.action_mark_achieved()
        objective.action_reset_draft()
        evaluation = self.env['iso.supplier.evaluation'].create({'partner_id': self.partner.id})
        evaluation.action_complete()
        evaluation.action_reset_draft()
        for record, finish in ((risk, 'close'), (objective, 'close'), (evaluation, 'complete')):
            self.assertEqual(record._iso_trail_entries().mapped('event'), [finish, 'reopen'], record._name)

    def test_clause_exclusion_needs_justification(self):
        clause = self.env.ref('iso_compliance.clause_9001_2026_8_3')
        with self.assertRaises(ValidationError):
            clause.write({'applicable': False})
        clause.write({'applicable': False, 'exclusion_justification': 'No design activities.'})
        self.assertEqual(clause.readiness, 'excluded')

    def test_supplier_scores_are_percentages(self):
        with self.assertRaises(ValidationError):
            self.env['iso.supplier.evaluation'].create({'partner_id': self.partner.id, 'quality_score': 140})
        with self.assertRaises(ValidationError):
            self.env['iso.supplier.evaluation'].create({'partner_id': self.partner.id, 'delivery_score': -5})


@tagged('post_install', '-at_install')
class TestAccessWithoutIsoRights(TestIsoComplianceCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_sales = cls.env['res.users'].create({
            'name': 'Plain Employee', 'login': 'plain_employee',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id])],
        })
        cls.env['iso.supplier.evaluation'].create({'partner_id': cls.partner.id}).action_complete()

    def test_contact_form_opens_for_users_without_iso_access(self):
        partner = self.partner.with_user(self.user_sales)
        view = partner.get_views([(False, 'form')])['views']['form']
        fields_in_view = view['fields'] if 'fields' in view else {}
        partner.web_read({name: {} for name in fields_in_view if name in partner._fields})
        # the ISO statistics stay available to ISO users
        self.assertEqual(self.partner.with_user(self.user_basic).iso_evaluation_count, 1)

    def test_iso_forms_open_for_users_without_project_access(self):
        ncr = self.env['iso.ncr'].create({'description': 'Scratch on panel'})
        capa = self.env['iso.capa'].create({'ncr_id': ncr.id})
        capa.action_create_task()
        risk = self.env['iso.risk'].create({'title': 'Power outage'})
        review = self.env['iso.management.review'].create({})
        reader = self.user_basic
        self.assertFalse(reader.has_group('project.group_project_user'))
        self.assertEqual(capa.with_user(reader).task_count, 1)
        self.assertEqual(risk.with_user(reader).task_count, 0)
        self.assertEqual(review.with_user(reader).action_task_count, 0)

    def test_auditor_creates_action_tasks(self):
        """CAPA actions and risk treatments are Project tasks: auditors manage them."""
        ncr = self.env['iso.ncr'].create({'description': 'Scratch on panel'})
        capa = self.env['iso.capa'].with_user(self.user_auditor).create({'ncr_id': ncr.id})
        action = capa.action_create_task()
        task = self.env['project.task'].with_user(self.user_auditor).browse(action['res_id'])
        self.assertEqual(task.iso_capa_id, capa)
        risk = self.env['iso.risk'].with_user(self.user_auditor).create({'title': 'Power outage'})
        risk.action_create_task()
        self.assertEqual(risk.task_count, 1)


@tagged('post_install', '-at_install')
class TestDashboardEquipment(TestIsoComplianceCommon):

    def test_failed_calibration_counts_as_overdue(self):
        before = self.env['iso.ncr'].get_dashboard_data()['equipment_overdue']
        equipment = self.env['iso.equipment'].create({'name': 'Torque wrench'})
        self.env['iso.equipment.calibration'].create({'equipment_id': equipment.id, 'result': 'pass'})
        self.assertEqual(self.env['iso.ncr'].get_dashboard_data()['equipment_overdue'], before)
        self.env['iso.equipment.calibration'].create({'equipment_id': equipment.id, 'result': 'fail'})
        equipment.invalidate_recordset()
        self.assertEqual(equipment.calibration_status, 'overdue')
        self.assertEqual(self.env['iso.ncr'].get_dashboard_data()['equipment_overdue'], before + 1)


@tagged('post_install', '-at_install')
class TestPortalComplaintOwner(HttpCase):

    def test_portal_complaint_is_not_assigned_to_the_customer(self):
        portal_user = self.env['res.users'].create({
            'name': 'Customer Contact', 'login': 'iso_portal_customer', 'password': 'iso_portal_customer',
            'group_ids': [(6, 0, [self.env.ref('base.group_portal').id])],
        })
        manager = self.env['res.users'].create({
            'name': 'Quality Lead', 'login': 'iso_quality_lead',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('iso_compliance.group_iso_manager').id])],
        })
        self.env['ir.config_parameter'].sudo().set_param(
            'iso_compliance.complaint_responsible_id', str(manager.id))
        self.authenticate('iso_portal_customer', 'iso_portal_customer')
        form = self.url_open('/my/complaints/new')
        self.assertEqual(form.status_code, 200)
        csrf_token = re.search(r'name="csrf_token" value="([^"]+)"', form.text).group(1)
        res = self.url_open('/my/complaints/submit', data={
            'subject': 'Hinge broke after a week', 'description': 'Door 4', 'csrf_token': csrf_token,
        })
        self.assertEqual(res.status_code, 200)
        complaint = self.env['iso.complaint'].search([('subject', '=', 'Hinge broke after a week')])
        self.assertTrue(complaint)
        self.assertNotEqual(complaint.responsible_id, portal_user)
        self.assertEqual(complaint.responsible_id, manager)
