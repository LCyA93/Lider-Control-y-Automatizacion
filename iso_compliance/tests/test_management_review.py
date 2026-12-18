# -*- coding: utf-8 -*-

from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestManagementReview(TestIsoComplianceCommon):

    def test_pull_snapshot_and_workflow(self):
        review = self.env['iso.management.review'].create({
            'attendee_ids': [(6, 0, [self.user_manager.id, self.user_auditor.id])],
        })
        self.assertTrue(review.name.startswith('MRV/'))
        self.assertFalse(review.kpi_snapshot)

        review.action_pull_snapshot()
        self.assertTrue(review.kpi_snapshot)
        self.assertIn('Open NCRs', review.kpi_snapshot)

        review.action_hold()
        self.assertEqual(review.state, 'held')

        action = review.action_create_action_task()
        task = self.env['project.task'].browse(action['res_id'])
        self.assertEqual(task.iso_review_id, review)
        self.assertEqual(review.action_task_count, 1)

        review.action_close()
        self.assertEqual(review.state, 'closed')

    def test_hold_auto_pulls_snapshot_if_missing(self):
        review = self.env['iso.management.review'].create({})
        self.assertFalse(review.kpi_snapshot)
        review.action_hold()
        self.assertTrue(review.kpi_snapshot)
