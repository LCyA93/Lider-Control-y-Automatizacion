# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestReadiness(TestIsoComplianceCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.clause_a = cls.env['iso.standard.clause'].create({'code': 'T.1', 'title': 'Test A', 'standard': 'other'})

    def _approved_doc(self, clauses):
        doc = self.env['iso.document'].create({
            'name': 'Evidence doc', 'category': 'sop', 'reviewer_id': self.user_auditor.id,
            'clause_ids': [(6, 0, clauses.ids)],
        })
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        return doc

    def _done_audit_on(self, clause, result='compliant'):
        audit = self.env['iso.audit'].create({
            'line_ids': [(0, 0, {'clause_id': clause.id, 'question': 'Q?', 'result': result})]})
        audit.action_confirm()
        audit.action_start()
        audit.action_done()
        return audit

    def test_readiness_progression(self):
        clause = self.clause_a
        self.assertEqual(clause.readiness, 'gap')

        self._approved_doc(clause)
        clause.invalidate_recordset()
        self.assertEqual(clause.doc_count, 1)
        self.assertEqual(clause.readiness, 'partial', 'documented but never audited')
        self.assertIn('never audited', clause.readiness_notes.lower())

        self._done_audit_on(clause)
        clause.invalidate_recordset()
        self.assertEqual(clause.last_audit_date, fields.Date.context_today(clause))
        self.assertEqual(clause.readiness, 'ready')

        major = self.env['iso.ncr'].create({'description': 'x', 'clause_id': clause.id, 'severity': 'major'})
        clause.invalidate_recordset()
        self.assertEqual(clause.readiness, 'partial')
        major.severity = 'critical'
        clause.invalidate_recordset()
        self.assertEqual(clause.readiness, 'gap')

    def test_audit_outside_window_is_not_ready(self):
        audit = self._done_audit_on(self.clause_a)
        self.env.flush_all()
        self.env.cr.execute("UPDATE iso_audit SET date_end = %s WHERE id = %s",
                            (fields.Datetime.now() - timedelta(days=500), audit.id))
        self.env.invalidate_all()
        self.assertEqual(self.clause_a.readiness, 'partial')
        self.assertIn('outside', self.clause_a.readiness_notes)

    def test_excluded_clause_needs_no_evidence(self):
        self.clause_a.write({'applicable': False, 'exclusion_justification': 'No design activity'})
        self.assertEqual(self.clause_a.readiness, 'excluded')

    def test_search_and_summary(self):
        self._approved_doc(self.clause_a)
        self._done_audit_on(self.clause_a)
        ready = self.env['iso.standard.clause'].search([('readiness', '=', 'ready')])
        self.assertIn(self.clause_a, ready)
        gaps = self.env['iso.standard.clause'].search([('readiness', '!=', 'ready')])
        self.assertNotIn(self.clause_a, gaps)
        summary = {s['standard']: s for s in self.env['iso.standard.clause'].get_readiness_summary()}
        self.assertIn('other', summary)
        self.assertGreaterEqual(summary['other']['ready'], 1)

    def test_clauses_sort_naturally(self):
        codes = self.env['iso.standard.clause'].search([('standard', '=', 'iso9001')]).mapped('code')
        self.assertLess(codes.index('4.1'), codes.index('10.2'))
        self.assertLess(codes.index('9.3'), codes.index('10.2'))

    def test_standards_in_use_filter(self):
        Clause = self.env['iso.standard.clause']
        self.assertFalse(Clause.search([('standard_in_use', '=', True), ('standard', '=', 'other')]))
        self._approved_doc(self.clause_a)
        self.assertIn(self.clause_a, Clause.search([('standard_in_use', '=', True)]))
        self.assertNotIn(self.clause_a, Clause.search([('standard_in_use', '=', False)]))

    def test_readiness_report_renders(self):
        clauses = self.env['iso.standard.clause'].search([('standard', '=', 'iso9001')])
        html = self.env['ir.actions.report']._render_qweb_html(
            'iso_compliance.report_iso_readiness', clauses.ids)[0]
        self.assertIn(b'Certification Readiness Report', html)

    def test_dashboard_and_review_include_new_kpis(self):
        self._approved_doc(self.clause_a)
        self._done_audit_on(self.clause_a)
        data = self.env['iso.ncr'].get_dashboard_data()
        self.assertIn('readiness', data)
        self.assertIn('training_rate', data)
        review = self.env['iso.management.review'].create({})
        review.action_pull_snapshot()
        self.assertIn('Certification Readiness', review.kpi_snapshot)


@tagged('post_install', '-at_install')
class TestTraining(TestIsoComplianceCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.outsider = cls.env['res.users'].create({
            'name': 'No ISO Access', 'login': 'iso_outsider',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id])],
        })
        cls.audience = cls.env['iso.training.audience'].create({
            'name': 'Warehouse', 'user_ids': [(6, 0, [cls.user_basic.id, cls.user_auditor.id])],
        })
        cls.activity_type = cls.env.ref('iso_compliance.mail_activity_type_read_acknowledge')

    def _approve(self, doc):
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()

    def _training_activities(self, doc, user=None):
        domain = [('res_model', '=', 'iso.document'), ('res_id', '=', doc.id),
                  ('activity_type_id', '=', self.activity_type.id)]
        if user:
            domain.append(('user_id', '=', user.id))
        return self.env['mail.activity'].search(domain)

    def _doc(self):
        return self.env['iso.document'].create({
            'name': 'Picking SOP', 'category': 'sop', 'reviewer_id': self.user_manager.id,
            'audience_ids': [(6, 0, self.audience.ids)],
            'required_user_ids': [(6, 0, [self.user_manager.id, self.outsider.id])],
        })

    def test_required_readers_and_activities(self):
        doc = self._doc()
        # not in force yet: nobody is asked to read a draft
        self.assertEqual(doc.training_required_count, 0)
        self.assertFalse(self._training_activities(doc))

        self._approve(doc)
        self.assertEqual(doc.training_reader_ids, self.user_basic | self.user_auditor | self.user_manager,
                         'users without ISO access are never required readers')
        self.assertEqual(doc.training_required_count, 3)
        self.assertEqual(doc.training_done_count, 0)
        self.assertEqual(len(self._training_activities(doc)), 3)

        doc.with_user(self.user_basic).action_acknowledge()
        doc.invalidate_recordset()
        self.assertEqual(doc.training_done_count, 1)
        self.assertAlmostEqual(doc.training_rate, 100 / 3, places=2)
        self.assertFalse(self._training_activities(doc, self.user_basic))

        # reminders are not duplicated
        self.env['iso.document']._cron_training_reminders()
        self.assertEqual(len(self._training_activities(doc)), 2)

    def test_training_matrix_view(self):
        doc = self._doc()
        self._approve(doc)
        doc.with_user(self.user_basic).action_acknowledge()
        self.env.flush_all()
        rows = self.env['iso.training.status'].search([('document_id', '=', doc.id)])
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows.filtered(lambda r: r.user_id == self.user_basic).state, 'done')
        self.assertEqual(sum(rows.mapped('pending_count')), 2)
        self.assertNotIn(self.outsider, rows.user_id)
        # auditor-only report
        with self.assertRaises(Exception):
            self.env['iso.training.status'].with_user(self.user_basic).search([])

    def test_new_revision_requires_training_again(self):
        doc = self._doc()
        self._approve(doc)
        doc.with_user(self.user_basic).action_acknowledge()
        doc.action_new_version()
        doc.invalidate_recordset()
        self.assertIn(self.user_basic, doc.training_reader_ids)
        self.assertNotIn(self.user_basic, doc.training_pending_ids, 'v1 still in force')
        self._approve(doc)
        doc.invalidate_recordset()
        self.assertIn(self.user_basic, doc.training_pending_ids, 'v2 must be read')
        self.assertTrue(self._training_activities(doc, self.user_basic))
        # readers who never read v1 have their open reminder moved on to v2
        self.assertIn('v2.0', self._training_activities(doc, self.user_auditor).summary)
        self.assertEqual(len(self._training_activities(doc, self.user_auditor)), 1)
        # acknowledging leaves no chatter noise
        messages = len(doc.message_ids)
        doc.with_user(self.user_basic).action_acknowledge()
        self.assertEqual(len(doc.message_ids), messages)

    def test_my_training(self):
        doc = self._doc()
        self._approve(doc)
        Document = self.env['iso.document'].with_user(self.user_basic)
        self.assertIn(doc, Document.search([('is_training_pending_for_me', '=', True)]))
        doc.with_user(self.user_basic).action_acknowledge()
        self.assertNotIn(doc, Document.search([('is_training_pending_for_me', '=', True)]))

    def test_adding_audience_members_schedules_training(self):
        doc = self._doc()
        self._approve(doc)
        newcomer = self.env['res.users'].create({
            'name': 'Newcomer', 'login': 'iso_newcomer',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('iso_compliance.group_iso_user').id])],
        })
        self.audience.write({'user_ids': [(4, newcomer.id)]})
        self.assertTrue(self._training_activities(doc, newcomer))

    def test_obsolete_document_clears_training(self):
        doc = self._doc()
        self._approve(doc)
        doc.action_obsolete()
        self.assertFalse(self._training_activities(doc))
        self.assertEqual(doc.training_required_count, 0)


@tagged('post_install', '-at_install')
class TestQuickWins(TestIsoComplianceCommon):

    def test_root_cause_changes_are_tracked(self):
        ncr = self.env['iso.ncr'].create({'description': 'Defect', 'root_cause': 'First guess'})
        self.env.flush_all()
        self.env.cr.precommit.run()  # end of the "creation" transaction
        ncr.root_cause = 'Real cause'
        self.env.flush_all()
        self.env.cr.precommit.run()  # tracking values are written at commit time
        values = ncr.message_ids.tracking_value_ids.filtered(lambda t: t.field_id.name == 'root_cause')
        self.assertTrue(values)

    def test_manager_only_reopen_is_opt_in(self):
        def closed_ncr():
            ncr = self.env['iso.ncr'].create({'description': 'Defect'})
            ncr.action_start_investigation()
            ncr.action_close()
            return ncr
        ncr = closed_ncr()
        ncr.with_user(self.user_basic).action_reopen()  # default: unchanged behaviour
        self.assertEqual(ncr.state, 'investigating')

        self.env['ir.config_parameter'].sudo().set_param('iso_compliance.reopen_manager_only', 'True')
        ncr = closed_ncr()
        with self.assertRaises(UserError):
            ncr.with_user(self.user_basic).action_reopen()
        ncr.with_user(self.user_manager).action_reopen()
        self.assertEqual(ncr.state, 'investigating')

    def test_snapshot_frozen_once_held(self):
        review = self.env['iso.management.review'].create({})
        review.action_hold()
        self.env['iso.ncr'].create({'description': 'Raised after the meeting'})
        with self.assertRaises(UserError):
            review.action_pull_snapshot()
        review.action_reset_draft()
        review.action_pull_snapshot()

    def test_more_records_are_locked(self):
        evaluation = self.env['iso.supplier.evaluation'].create({'partner_id': self.partner.id})
        evaluation.action_complete()
        with self.assertRaises(UserError):
            evaluation.quality_score = 10
        objective = self.env['iso.objective'].create({'name': 'OTD', 'target_value': 95, 'actual_value': 96})
        objective.action_start()
        objective.action_mark_achieved()
        with self.assertRaises(UserError):
            objective.actual_value = 50
        risk = self.env['iso.risk'].create({'title': 'Supplier failure'})
        risk.action_close()
        with self.assertRaises(UserError):
            risk.impact = '5'
        risk.action_reopen()
        risk.impact = '5'

    def test_calibration_history_is_frozen(self):
        equipment = self.env['iso.equipment'].create({'name': 'Caliper'})
        old = self.env['iso.equipment.calibration'].create({
            'equipment_id': equipment.id, 'date': fields.Date.today() - timedelta(days=365)})
        old.certificate_number = 'C-1'  # latest entry: still correctable
        new = self.env['iso.equipment.calibration'].create({'equipment_id': equipment.id})
        with self.assertRaises(UserError):
            old.certificate_number = 'C-1b'
        with self.assertRaises(UserError):
            old.unlink()
        new.certificate_number = 'C-2'
        self.assertTrue(old.is_frozen)
        self.assertFalse(new.is_frozen)
