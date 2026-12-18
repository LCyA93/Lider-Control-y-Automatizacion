# -*- coding: utf-8 -*-

from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestRiskObjective(TestIsoComplianceCommon):

    def test_risk_scoring_levels(self):
        cases = [
            ('1', '1', 1, 'low'),
            ('2', '2', 4, 'medium'),
            ('3', '3', 9, 'high'),
            ('4', '4', 16, 'critical'),
            ('5', '5', 25, 'critical'),
        ]
        for likelihood, impact, expected_score, expected_level in cases:
            risk = self.env['iso.risk'].create({
                'title': 'Test risk',
                'likelihood': likelihood,
                'impact': impact,
            })
            self.assertEqual(risk.risk_score, expected_score)
            self.assertEqual(risk.risk_level, expected_level)

    def test_risk_workflow_and_treatment_task(self):
        risk = self.env['iso.risk'].create({
            'title': 'Key supplier single point of failure',
            'likelihood': '4',
            'impact': '4',
            'responsible_id': self.user_auditor.id,
        })
        risk.action_assess()
        self.assertEqual(risk.state, 'assessed')
        risk.action_start_treating()
        self.assertEqual(risk.state, 'treating')

        task_action = risk.action_create_task()
        task = self.env['project.task'].browse(task_action['res_id'])
        self.assertEqual(task.iso_risk_id, risk)
        self.assertEqual(risk.task_count, 1)

        risk.action_monitor()
        self.assertEqual(risk.state, 'monitoring')
        risk.action_close()
        self.assertEqual(risk.state, 'closed')

    def test_objective_progress_computation(self):
        objective = self.env['iso.objective'].create({
            'name': 'Reduce complaint rate',
            'target_value': 20.0,
            'actual_value': 5.0,
        })
        self.assertEqual(objective.progress, 25.0)

        objective.action_start()
        self.assertEqual(objective.state, 'in_progress')
        objective.action_mark_achieved()
        self.assertEqual(objective.state, 'achieved')

    def test_objective_progress_no_division_by_zero(self):
        objective = self.env['iso.objective'].create({'name': 'No target set', 'target_value': 0.0})
        self.assertEqual(objective.progress, 0.0)
