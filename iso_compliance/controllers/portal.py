# -*- coding: utf-8 -*-

from odoo import http, _
from odoo.exceptions import AccessError, MissingError
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal, pager as portal_pager


class IsoComplianceCustomerPortal(CustomerPortal):

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'complaint_count' in counters:
            values['complaint_count'] = request.env['iso.complaint'].search_count(
                self._prepare_complaint_domain()
            ) if request.env['iso.complaint'].has_access('read') else 0
        return values

    def _prepare_complaint_domain(self):
        partner = request.env.user.partner_id
        return [('partner_id', 'child_of', partner.commercial_partner_id.id)]

    def _prepare_searchbar_sortings(self):
        return {
            'date': {'label': _('Newest'), 'order': 'date_received desc'},
            'state': {'label': _('Status'), 'order': 'state'},
        }

    @http.route(['/my/complaints', '/my/complaints/page/<int:page>'], type='http', auth='user', website=True)
    def portal_my_complaints(self, page=1, sortby=None, **kw):
        values = self._prepare_portal_layout_values()
        Complaint = request.env['iso.complaint']
        domain = self._prepare_complaint_domain()

        searchbar_sortings = self._prepare_searchbar_sortings()
        if not sortby:
            sortby = 'date'
        order = searchbar_sortings[sortby]['order']

        complaint_count = Complaint.search_count(domain)
        pager = portal_pager(
            url='/my/complaints',
            url_args={'sortby': sortby},
            total=complaint_count,
            page=page,
            step=self._items_per_page,
        )
        complaints = Complaint.search(domain, order=order, limit=self._items_per_page, offset=pager['offset'])
        request.session['my_complaints_history'] = complaints.ids[:100]

        values.update({
            'complaints': complaints,
            'page_name': 'complaint',
            'default_url': '/my/complaints',
            'pager': pager,
            'searchbar_sortings': searchbar_sortings,
            'sortby': sortby,
        })
        return request.render('iso_compliance.portal_my_complaints', values)

    @http.route(['/my/complaints/<int:complaint_id>'], type='http', auth='user', website=True)
    def portal_my_complaint(self, complaint_id, **kw):
        try:
            complaint_sudo = self._document_check_access('iso.complaint', complaint_id)
        except (AccessError, MissingError):
            return request.redirect('/my')

        values = self._get_page_view_values(
            complaint_sudo, None, {}, 'my_complaints_history', False, **kw
        )
        return request.render('iso_compliance.portal_my_complaint', values)

    @http.route(['/my/complaints/new'], type='http', auth='user', website=True)
    def portal_new_complaint_form(self, **kw):
        values = self._prepare_portal_layout_values()
        values.update({'page_name': 'complaint', 'error': kw.get('error'), 'error_message': kw.get('error_message')})
        return request.render('iso_compliance.portal_new_complaint', values)

    @http.route(['/my/complaints/submit'], type='http', auth='user', website=True, methods=['POST'])
    def portal_submit_complaint(self, **post):
        subject = (post.get('subject') or '').strip()
        description = (post.get('description') or '').strip()
        if not subject:
            return request.redirect('/my/complaints/new?error=1&error_message=%s' % _('Subject is required.'))

        partner = request.env.user.partner_id
        complaint = request.env['iso.complaint'].sudo().create({
            'partner_id': partner.id,
            'subject': subject,
            'description': description,
            'channel': 'portal',
        })
        return request.redirect('/my/complaints/%d' % complaint.id)
