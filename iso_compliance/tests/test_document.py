# -*- coding: utf-8 -*-

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestDocument(TestIsoComplianceCommon):

    def test_document_creates_initial_version(self):
        doc = self.env['iso.document'].create({'name': 'Quality Manual', 'category': 'sop'})
        self.assertTrue(doc.reference.startswith('DOC/'))
        self.assertEqual(len(doc.version_ids), 1)
        self.assertEqual(doc.current_version_number, '1.0')

    def test_submit_review_requires_reviewer(self):
        doc = self.env['iso.document'].create({'name': 'Work Instruction A', 'category': 'work_instruction'})
        with self.assertRaises(UserError):
            doc.action_submit_review()

        doc.reviewer_id = self.user_auditor
        doc.action_submit_review()
        self.assertEqual(doc.state, 'review')

    def test_multi_level_approval_workflow(self):
        doc = self.env['iso.document'].create({
            'name': 'Policy A',
            'category': 'policy',
            'reviewer_id': self.user_auditor.id,
        })
        doc.action_submit_review()
        self.assertEqual(doc.state, 'review')

        doc.action_complete_review()
        self.assertEqual(doc.state, 'pending_approval')

        doc.approver_id = self.user_manager
        doc.action_approve()
        self.assertEqual(doc.state, 'approved')
        self.assertTrue(doc.review_date)

    def test_acknowledgment_and_new_version(self):
        doc = self.env['iso.document'].create({
            'name': 'SOP A',
            'category': 'sop',
            'reviewer_id': self.user_auditor.id,
        })
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()

        self.assertFalse(doc.is_acknowledged_by_me)
        doc.action_acknowledge()
        self.assertTrue(doc.is_acknowledged_by_me)
        self.assertEqual(doc.ack_count, 1)

        # acknowledging again does not duplicate the record
        doc.action_acknowledge()
        self.assertEqual(doc.ack_count, 1)

        doc.action_new_version()
        self.assertEqual(doc.state, 'draft')
        self.assertEqual(doc.current_version_number, '2.0')
        # v1.0 stays the revision in force while v2.0 is drafted, so the reader's
        # acknowledgment of it still counts
        self.assertEqual(doc.effective_version_number, '1.0')
        self.assertTrue(doc.is_acknowledged_by_me)

        # once v2.0 is approved it replaces v1.0 and has to be acknowledged afresh
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        self.assertEqual(doc.effective_version_number, '2.0')
        self.assertFalse(doc.is_acknowledged_by_me)

    def test_new_version_requires_approved_state(self):
        doc = self.env['iso.document'].create({'name': 'Draft Doc', 'category': 'form'})
        with self.assertRaises(UserError):
            doc.action_new_version()

    def test_current_version_is_the_latest_not_the_oldest(self):
        doc = self.env['iso.document'].create({
            'name': 'Multi-Revision SOP',
            'category': 'sop',
            'reviewer_id': self.user_auditor.id,
        })
        self.assertEqual(doc.current_version_number, '1.0')

        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        doc.action_new_version()
        self.assertEqual(doc.current_version_number, '2.0')

        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        doc.action_new_version()
        self.assertEqual(doc.current_version_number, '3.0')
        self.assertEqual(len(doc.version_ids), 3)

    def test_approval_requires_assigned_approver_or_manager(self):
        doc = self.env['iso.document'].create({
            'name': 'Restricted Policy',
            'category': 'policy',
            'reviewer_id': self.user_auditor.id,
            'approver_id': self.user_manager.id,
        })
        doc.action_submit_review()
        doc.action_complete_review()

        # an auditor who is neither the assigned approver nor a manager cannot approve
        with self.assertRaises(UserError):
            doc.with_user(self.user_auditor).action_approve()
        self.assertEqual(doc.state, 'pending_approval')

        # the assigned approver can
        doc.with_user(self.user_manager).action_approve()
        self.assertEqual(doc.state, 'approved')

    def test_view_acknowledgments_action_uses_a_real_view(self):
        doc = self.env['iso.document'].create({'name': 'SOP B', 'category': 'sop'})
        doc.action_acknowledge()
        action = doc.action_view_acknowledgments()
        self.assertTrue(action['views'])
        # the view must actually resolve and expose more than just an ID column
        view = self.env['ir.ui.view'].browse(action['views'][0][0])
        self.assertIn('user_id', view.arch)
