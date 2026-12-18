# -*- coding: utf-8 -*-

from urllib.parse import quote

from werkzeug.exceptions import Forbidden, NotFound

from odoo import fields, http
from odoo.http import request

# Fetch destinations a browser sends when the file is opened as a page or embedded,
# rather than loaded by the PDF viewer script (fetch/XHR sends "empty").
DIRECT_OPEN_DESTINATIONS = ('document', 'iframe', 'frame', 'embed', 'object')


class IsoDocumentViewer(http.Controller):

    def _iso_get_viewable_version(self, version_id):
        version = request.env['iso.document.version'].browse(version_id).exists()
        if not version or not version.has_access('read') or not version.document_id.has_access('read'):
            raise NotFound()
        if not version.has_file or not version._iso_can_view_file():
            raise Forbidden()
        return version

    @http.route('/iso_compliance/document/version/<int:version_id>/view', type='http', auth='user')
    def iso_document_viewer(self, version_id, **kwargs):
        version = self._iso_get_viewable_version(version_id)
        document = version.document_id
        viewed_at = fields.Datetime.context_timestamp(version, fields.Datetime.now())
        file_url = '/iso_compliance/document/version/%s/file' % version.id
        response = request.render('iso_compliance.document_viewer_page', {
            'version': version,
            'viewer_url': '/web/static/lib/pdfjs/web/viewer.html?file=%s' % quote(file_url, safe=''),
            'document': document,
            'is_pdf': version.file_mimetype == 'application/pdf',
            'can_download': version._iso_can_download_files(),
            'viewer_name': request.env.user.name,
            'viewed_at': viewed_at.strftime('%Y-%m-%d %H:%M'),
            'state_label': dict(version._fields['state']._description_selection(request.env)).get(version.state),
        })
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = "frame-ancestors 'self'"
        return response

    @http.route('/iso_compliance/document/version/<int:version_id>/file', type='http', auth='user')
    def iso_document_file(self, version_id, **kwargs):
        """Serve a revision to the in-browser viewer.

        Users without the file right get PDFs only, and only when the viewer script asks
        for them: opening this URL directly in a tab (which would show the browser's own
        PDF viewer with its download button) is refused.
        """
        version = self._iso_get_viewable_version(version_id)
        if not version._iso_can_download_files():
            if version.file_mimetype != 'application/pdf':
                raise Forbidden()
            fetch_dest = request.httprequest.headers.get('Sec-Fetch-Dest')
            if fetch_dest in DIRECT_OPEN_DESTINATIONS:
                raise Forbidden()
        stream = request.env['ir.binary']._get_stream_from(
            version.sudo(), 'attachment', filename_field='attachment_filename')
        response = stream.get_response(as_attachment=False, immutable=False)
        response.headers['Cache-Control'] = 'no-store, private'
        return response
