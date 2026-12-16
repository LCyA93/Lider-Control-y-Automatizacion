# -*- coding: utf-8 -*-

from odoo.tests import Form, tagged

from .common import TestIsoComplianceCommon


@tagged('post_install', '-at_install')
class TestIso9001Edition2026(TestIsoComplianceCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Clause = cls.env['iso.standard.clause']
        cls.c2015_75 = cls.env.ref('iso_compliance.clause_7_5')
        cls.c2026_75 = cls.env.ref('iso_compliance.clause_9001_2026_7_5')

    def _approved_doc(self, clauses):
        doc = self.env['iso.document'].create({
            'name': 'Document Control Procedure', 'category': 'sop',
            'reviewer_id': self.user_auditor.id, 'clause_ids': [(6, 0, clauses.ids)],
        })
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        return doc

    def _done_audit_on(self, clause):
        audit = self.env['iso.audit'].create({
            'standard': clause.standard,
            'line_ids': [(0, 0, {'clause_id': clause.id, 'question': 'Q?', 'result': 'compliant'})]})
        audit.action_confirm()
        audit.action_start()
        audit.action_done()
        return audit

    def test_clause_library_and_checklist(self):
        clauses = self.Clause.search([('standard', '=', 'iso9001_2026')])
        codes = clauses.mapped('code')
        self.assertEqual(len(clauses), 27)
        for code in ('4.1', '5.1', '6.1', '6.3', '7.3', '8.4', '9.2', '10.1', '10.2'):
            self.assertIn(code, codes)
        self.assertNotIn('10.3', codes, '10.3 is consolidated into 10.1 in the 2026 edition')
        self.assertLess(codes.index('9.3'), codes.index('10.1'))

        template = self.env.ref('iso_compliance.audit_template_iso9001_2026_general')
        self.assertEqual(template.standard, 'iso9001_2026')
        self.assertEqual(set(template.line_ids.clause_id.mapped('standard')), {'iso9001_2026'})

    def test_editions_are_distinguishable(self):
        self.assertIn('9001:2026', self.c2026_75.display_name)
        self.assertIn('9001:2015', self.c2015_75.display_name)
        found = self.Clause.name_search('Documented information')
        self.assertTrue({self.c2015_75.id, self.c2026_75.id} <= {r[0] for r in found})

    def test_predecessors_linked(self):
        self.assertEqual(self.c2026_75.predecessor_ids, self.c2015_75)
        self.assertEqual(self.env.ref('iso_compliance.clause_9001_2026_10_1').predecessor_ids,
                         self.env.ref('iso_compliance.clause_10_3'))
        self.assertFalse(self.env.ref('iso_compliance.clause_9001_2026_6_3').predecessor_ids,
                         'no 6.3 clause in the 2015 library')
        # running the linker again changes nothing
        self.Clause._iso_link_edition_predecessors()
        self.assertEqual(self.c2026_75.predecessor_ids, self.c2015_75)

    def test_2015_evidence_counts_for_2026(self):
        self._approved_doc(self.c2015_75)
        ncr = self.env['iso.ncr'].create({
            'description': 'Uncontrolled copy found', 'severity': 'major', 'clause_id': self.c2015_75.id})
        self.assertEqual(self.c2026_75.doc_count, 1)
        self.assertEqual(self.c2026_75.open_ncr_count, 1)
        self.assertEqual(self.c2026_75.open_major_ncr_count, 1)
        action = self.c2026_75.action_view_evidence_ncrs()
        self.assertIn(ncr, self.env['iso.ncr'].search(action['domain']))

    def test_document_linked_to_both_editions_counts_once(self):
        self._approved_doc(self.c2015_75 | self.c2026_75)
        self.assertEqual(self.c2026_75.doc_count, 1)
        self.assertEqual(self.c2015_75.doc_count, 1)

    def test_audits_do_not_carry_over(self):
        self._approved_doc(self.c2015_75)
        self._done_audit_on(self.c2015_75)
        self.assertEqual(self.c2015_75.readiness, 'ready')
        self.assertFalse(self.c2026_75.last_audit_date)
        self.assertEqual(self.c2026_75.readiness, 'partial', 'documented but not yet audited against 2026')

        self._done_audit_on(self.c2026_75)
        self.c2026_75.invalidate_recordset()  # readiness is computed live, not stored
        self.assertEqual(self.c2026_75.readiness, 'ready')
        summary = {s['standard']: s for s in self.Clause.get_readiness_summary()}
        self.assertIn('iso9001_2026', summary)
        self.assertGreaterEqual(summary['iso9001_2026']['ready'], 1)

    def test_default_standard_setting(self):
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param('iso_compliance.default_standard', 'iso9001_2026')
        self.assertEqual(self.env['iso.audit'].create({}).standard, 'iso9001_2026')
        ICP.set_param('iso_compliance.default_standard', 'iso9001')
        self.assertEqual(self.env['iso.audit'].create({}).standard, 'iso9001')
        self.assertEqual(self.env['iso.audit.template'].create({'name': 'Plant checklist'}).standard, 'iso9001')

    def test_template_sets_audit_standard(self):
        self.env['ir.config_parameter'].sudo().set_param('iso_compliance.default_standard', 'iso9001')
        with Form(self.env['iso.audit']) as audit_form:
            audit_form.template_id = self.env.ref('iso_compliance.audit_template_iso9001_2026_general')
            self.assertEqual(audit_form.standard, 'iso9001_2026')
        audit = audit_form.save()
        audit.action_load_template()
        self.assertEqual(set(audit.line_ids.clause_id.mapped('standard')), {'iso9001_2026'})
