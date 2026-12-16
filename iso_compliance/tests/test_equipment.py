# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestEquipment(TestIsoComplianceCommon):

    def test_calibration_chain_updates_next_due_date(self):
        equipment = self.env['iso.equipment'].create({
            'name': 'Digital Caliper',
            'calibration_frequency_days': 180,
        })
        self.assertTrue(equipment.reference.startswith('EQ/'))
        self.assertFalse(equipment.last_calibration_date)
        self.assertFalse(equipment.next_calibration_date)
        self.assertEqual(equipment.calibration_status, 'overdue')

        cal = self.env['iso.equipment.calibration'].create({
            'equipment_id': equipment.id,
            'result': 'pass',
        })
        self.assertEqual(equipment.last_calibration_date, cal.date)
        self.assertEqual(equipment.next_calibration_date, cal.date + timedelta(days=180))
        self.assertEqual(equipment.calibration_status, 'ok')

    def test_failed_calibration_not_counted(self):
        equipment = self.env['iso.equipment'].create({'name': 'Torque Wrench'})
        self.env['iso.equipment.calibration'].create({
            'equipment_id': equipment.id,
            'result': 'fail',
        })
        self.assertFalse(equipment.last_calibration_date)

    def test_equipment_lifecycle_state(self):
        equipment = self.env['iso.equipment'].create({'name': 'Scale'})
        equipment.action_set_out_of_service()
        self.assertEqual(equipment.state, 'out_of_service')
        equipment.action_set_active()
        self.assertEqual(equipment.state, 'active')
        equipment.action_retire()
        self.assertEqual(equipment.state, 'retired')

    def test_failed_calibration_after_pass_flags_status_immediately(self):
        equipment = self.env['iso.equipment'].create({
            'name': 'pH Meter',
            'calibration_frequency_days': 365,
        })
        self.env['iso.equipment.calibration'].create({
            'equipment_id': equipment.id,
            'result': 'pass',
            'date': fields.Date.today(),
        })
        self.assertEqual(equipment.calibration_status, 'ok')

        # a later failed check must flag the equipment out of 'ok' immediately, even though
        # the last *passing* result (and therefore next_calibration_date) is still in the future
        self.env['iso.equipment.calibration'].create({
            'equipment_id': equipment.id,
            'result': 'fail',
            'date': fields.Date.today() + timedelta(days=1),
        })
        self.assertEqual(equipment.calibration_status, 'overdue')

    def test_overdue_status_for_old_calibration(self):
        equipment = self.env['iso.equipment'].create({
            'name': 'Old Gauge',
            'calibration_frequency_days': 30,
        })
        self.env['iso.equipment.calibration'].create({
            'equipment_id': equipment.id,
            'result': 'pass',
            'date': fields.Date.today() - timedelta(days=60),
        })
        self.assertEqual(equipment.calibration_status, 'overdue')
