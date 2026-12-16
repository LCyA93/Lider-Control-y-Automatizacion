# -*- coding: utf-8 -*-

from odoo.tests.common import TransactionCase


class TestIsoComplianceCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        group_user = cls.env.ref('iso_compliance.group_iso_user')
        group_auditor = cls.env.ref('iso_compliance.group_iso_auditor')
        group_manager = cls.env.ref('iso_compliance.group_iso_manager')

        # tests that don't switch identity (with_user) run as the TransactionCase's default
        # user, which is the technical superuser - not base.user_admin, so it isn't a member
        # of group_iso_manager by default even though it bypasses ACLs. Grant it explicitly so
        # manager-only server-side checks (e.g. document approval, CAPA effectiveness
        # verification) don't block the existing "run as the default user" test baseline.
        cls.env.user.group_ids |= group_manager

        cls.user_basic = cls.env['res.users'].create({
            'name': 'ISO Basic User',
            'login': 'iso_basic_user',
            'email': 'iso_basic_user@example.com',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id, group_user.id])],
        })
        cls.user_auditor = cls.env['res.users'].create({
            'name': 'ISO Auditor User',
            'login': 'iso_auditor_user',
            'email': 'iso_auditor_user@example.com',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id, group_auditor.id])],
        })
        cls.user_manager = cls.env['res.users'].create({
            'name': 'ISO Manager User',
            'login': 'iso_manager_user',
            'email': 'iso_manager_user@example.com',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id, group_manager.id])],
        })

        cls.clause = cls.env.ref('iso_compliance.clause_8_7')
        cls.template = cls.env.ref('iso_compliance.audit_template_iso9001_general')

        cls.partner = cls.env['res.partner'].create({'name': 'Test Partner Co'})
