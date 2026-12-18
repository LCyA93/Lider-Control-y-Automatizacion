# -*- coding: utf-8 -*-

from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestSecurity(TestIsoComplianceCommon):

    def test_basic_user_cannot_create_audit(self):
        with self.assertRaises(AccessError):
            self.env['iso.audit'].with_user(self.user_basic).create({'audit_type': 'internal'})

    def test_auditor_can_create_audit(self):
        audit = self.env['iso.audit'].with_user(self.user_auditor).create({'audit_type': 'internal'})
        self.assertTrue(audit)

    def test_basic_user_can_create_and_edit_own_ncr(self):
        ncr = self.env['iso.ncr'].with_user(self.user_basic).create({'description': 'Reported by basic user'})
        ncr.with_user(self.user_basic).write({'description': 'Updated description'})
        self.assertEqual(ncr.description, 'Updated description')

    def test_basic_user_cannot_create_capa(self):
        ncr = self.env['iso.ncr'].create({'description': 'Defect'})
        with self.assertRaises(AccessError):
            self.env['iso.capa'].with_user(self.user_basic).create({'ncr_id': ncr.id})

    def test_only_manager_can_write_standard_clause(self):
        clause = self.env['iso.standard.clause'].create({
            'code': '99.1', 'title': 'Test clause', 'standard': 'other',
        })
        with self.assertRaises(AccessError):
            clause.with_user(self.user_auditor).write({'title': 'Changed by auditor'})
        clause.with_user(self.user_manager).write({'title': 'Changed by manager'})
        self.assertEqual(clause.title, 'Changed by manager')

    def test_only_manager_can_unlink_document(self):
        doc = self.env['iso.document'].create({'name': 'Doc to delete', 'category': 'form'})
        with self.assertRaises(AccessError):
            doc.with_user(self.user_auditor).unlink()
        doc.with_user(self.user_manager).unlink()

    def test_portal_user_only_sees_own_complaints(self):
        other_partner = self.env['res.partner'].create({'name': 'Other Customer'})
        portal_user = self.env['res.users'].create({
            'name': 'Portal User',
            'login': 'iso_portal_user',
            'email': 'iso_portal_user@example.com',
            'group_ids': [(6, 0, [self.env.ref('base.group_portal').id])],
            'partner_id': other_partner.id,
        })
        own_complaint = self.env['iso.complaint'].create({
            'partner_id': other_partner.id, 'subject': 'My own issue',
        })
        other_complaint = self.env['iso.complaint'].create({
            'partner_id': self.partner.id, 'subject': 'Someone else issue',
        })
        visible = self.env['iso.complaint'].with_user(portal_user).search([])
        self.assertIn(own_complaint, visible)
        self.assertNotIn(other_complaint, visible)
