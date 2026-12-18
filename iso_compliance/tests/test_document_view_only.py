# -*- coding: utf-8 -*-

import base64

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged

from .common import TestIsoComplianceCommon

PDF_V1 = base64.b64encode(b'%PDF-1.4\n% revision 1\n%%EOF\n')
PDF_V2 = base64.b64encode(b'%PDF-1.4\n% revision 2\n%%EOF\n')
DOCX = base64.b64encode(b'PK\x03\x04 not really a word file')


def set_view_only(env, enabled):
    env['res.config.settings'].create({'iso_document_view_only': enabled}).set_values()


class ViewOnlyMixin:

    @classmethod
    def _make_document(cls, env, reviewer):
        """An approved document at v2.0 (v1.0 superseded) with a v3.0 draft in revision."""
        doc = env['iso.document'].create({
            'name': 'Welding Procedure', 'category': 'sop',
            'reviewer_id': reviewer.id, 'approver_id': env.user.id,
        })
        doc.current_version_id.write({'attachment': PDF_V1, 'attachment_filename': 'v1.pdf'})
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        doc.action_new_version()
        doc.current_version_id.write({'attachment': PDF_V2, 'attachment_filename': 'v2.pdf'})
        doc.action_submit_review()
        doc.action_complete_review()
        doc.action_approve()
        doc.action_new_version()
        return doc


@tagged('post_install', '-at_install')
class TestDocumentViewOnly(TestIsoComplianceCommon, ViewOnlyMixin):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.doc = cls._make_document(cls.env, cls.user_auditor)
        versions = cls.doc.version_ids.sorted('id')
        cls.v1, cls.v2, cls.v3 = versions
        cls.file_group = cls.env.ref('iso_compliance.group_iso_document_file')

    def test_default_every_iso_user_can_download(self):
        self.assertFalse(self.env['res.config.settings'].create({}).iso_document_view_only)
        self.assertTrue(self.user_basic.has_group('iso_compliance.group_iso_document_file'))
        self.assertEqual(self.v2.with_user(self.user_basic).attachment, PDF_V2)
        self.assertTrue(self.v1.with_user(self.user_basic).can_view_file,
                        'without view-only mode superseded revisions stay available')

    def test_view_only_blocks_file_access(self):
        set_view_only(self.env, True)
        self.assertTrue(self.env['res.config.settings'].create({}).iso_document_view_only)
        self.assertFalse(self.user_basic.has_group('iso_compliance.group_iso_document_file'))

        with self.assertRaises(AccessError):
            self.v2.with_user(self.user_basic).attachment
        with self.assertRaises(AccessError):
            self.v2.with_user(self.user_basic).read(['attachment'])
        attachments = self.env['ir.attachment'].with_user(self.user_basic).search([
            ('res_model', '=', 'iso.document.version'), ('res_field', '=', 'attachment'),
            ('res_id', '=', self.v2.id)])
        self.assertFalse(attachments, 'the stored file must not be reachable through ir.attachment')
        self.assertNotIn('attachment', self.env['iso.document.version'].with_user(self.user_basic).fields_get())

        # managers keep full access
        self.assertTrue(self.user_manager.has_group('iso_compliance.group_iso_document_file'))
        self.assertEqual(self.v2.with_user(self.user_manager).attachment, PDF_V2)

    def test_view_only_revision_visibility(self):
        set_view_only(self.env, True)
        basic = self.user_basic
        self.assertEqual(self.doc.effective_version_id, self.v2)
        self.assertTrue(self.v2.with_user(basic).can_view_file, 'the revision in force is viewable')
        self.assertFalse(self.v1.with_user(basic).can_view_file, 'superseded revisions are not')
        self.assertFalse(self.v3.with_user(basic).can_view_file, 'drafts are not, for uninvolved users')
        self.assertTrue(self.v3.with_user(self.user_auditor).can_view_file, 'the reviewer sees the draft')
        self.assertFalse(self.v1.with_user(self.user_auditor).can_view_file)
        self.assertTrue(self.v1.with_user(self.user_manager).can_view_file)

        action = self.doc.with_user(basic).action_view_document()
        self.assertEqual(action['url'], '/iso_compliance/document/version/%s/view' % self.v2.id)
        with self.assertRaises(UserError):
            self.v1.with_user(basic).action_view_file()

    def test_view_only_user_can_still_revise(self):
        set_view_only(self.env, True)
        doc = self.env['iso.document'].create({'name': 'Torque Settings', 'category': 'sop'})
        doc.current_version_id.write({'attachment': PDF_V1, 'attachment_filename': 'v1.pdf'})
        doc.action_approve()
        doc.with_user(self.user_auditor).action_new_version()
        self.assertEqual(len(doc.version_ids), 2)
        self.assertEqual(doc.current_version_id.attachment, PDF_V1, 'the approved file is carried forward')
        self.assertTrue(doc.current_version_id.has_file)

    def test_disable_view_only_restores_access(self):
        set_view_only(self.env, True)
        self.user_basic.group_ids |= self.file_group
        set_view_only(self.env, False)
        self.assertEqual(self.v1.with_user(self.user_auditor).attachment, PDF_V1)
        set_view_only(self.env, True)
        self.assertTrue(self.user_basic.has_group('iso_compliance.group_iso_document_file'),
                        'a right granted directly to a user survives toggling the setting')


@tagged('post_install', '-at_install')
class TestDocumentViewerHttp(HttpCase, ViewOnlyMixin):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref('iso_compliance.group_iso_manager')
        base_group = cls.env.ref('base.group_user')
        iso_user = cls.env.ref('iso_compliance.group_iso_user')
        cls.reader = cls.env['res.users'].create({
            'name': 'Shop Floor Reader', 'login': 'iso_reader', 'password': 'iso_reader_pwd',
            'group_ids': [(6, 0, [base_group.id, iso_user.id])],
        })
        cls.manager = cls.env['res.users'].create({
            'name': 'Doc Controller', 'login': 'iso_controller', 'password': 'iso_controller_pwd',
            'group_ids': [(6, 0, [base_group.id, cls.env.ref('iso_compliance.group_iso_manager').id])],
        })
        cls.doc = cls._make_document(cls.env, cls.manager)
        cls.v1, cls.v2, cls.v3 = cls.doc.version_ids.sorted('id')
        set_view_only(cls.env, True)

    def _file_url(self, version):
        return '/iso_compliance/document/version/%s/file' % version.id

    def test_reader_views_effective_revision(self):
        self.authenticate('iso_reader', 'iso_reader_pwd')
        res = self.url_open('/iso_compliance/document/version/%s/view' % self.v2.id)
        self.assertEqual(res.status_code, 200)
        self.assertIn('Shop Floor Reader', res.text)
        self.assertIn('pdfjs/web/viewer.html', res.text)
        self.assertNotIn('download=true', res.text)

        res = self.url_open(self._file_url(self.v2), headers={'Sec-Fetch-Dest': 'empty'})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, base64.b64decode(PDF_V2))
        self.assertIn('inline', res.headers.get('Content-Disposition', ''))
        self.assertIn('no-store', res.headers.get('Cache-Control', ''))

    def test_reader_cannot_download(self):
        self.authenticate('iso_reader', 'iso_reader_pwd')
        res = self.url_open(self._file_url(self.v2), headers={'Sec-Fetch-Dest': 'document'})
        self.assertEqual(res.status_code, 403, 'opening the file directly in a tab is refused')
        res = self.url_open(self._file_url(self.v1), headers={'Sec-Fetch-Dest': 'empty'})
        self.assertEqual(res.status_code, 403, 'superseded revisions are refused')
        res = self.url_open('/iso_compliance/document/version/%s/view' % self.v1.id)
        self.assertEqual(res.status_code, 403)
        res = self.url_open('/web/content?model=iso.document.version&id=%s&field=attachment&download=true'
                            % self.v2.id)
        self.assertIn(res.status_code, (403, 404), 'the standard download route is refused')

    def test_reader_non_pdf_is_not_served(self):
        doc = self.env['iso.document'].create({'name': 'Checklist', 'category': 'form'})
        doc.current_version_id.write({'attachment': DOCX, 'attachment_filename': 'checklist.docx'})
        doc.action_approve()
        version = doc.effective_version_id
        self.authenticate('iso_reader', 'iso_reader_pwd')
        res = self.url_open('/iso_compliance/document/version/%s/view' % version.id)
        self.assertEqual(res.status_code, 200)
        self.assertIn('checklist.docx', res.text)
        self.assertNotIn('pdfjs', res.text)
        res = self.url_open(self._file_url(version), headers={'Sec-Fetch-Dest': 'empty'})
        self.assertEqual(res.status_code, 403)

    def test_manager_can_download(self):
        self.authenticate('iso_controller', 'iso_controller_pwd')
        res = self.url_open('/iso_compliance/document/version/%s/view' % self.v1.id)
        self.assertEqual(res.status_code, 200)
        self.assertIn('download=true', res.text)
        res = self.url_open('/web/content?model=iso.document.version&id=%s&field=attachment&download=true'
                            % self.v1.id)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, base64.b64decode(PDF_V1))
