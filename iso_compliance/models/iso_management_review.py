# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class IsoManagementReview(models.Model):
    _name = 'iso.management.review'
    _description = 'ISO Management Review'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'iso.lock.mixin', 'iso.signature.mixin']
    _order = 'date desc, id desc'

    _iso_signable_methods = ('action_close', 'action_reset_draft')
    _iso_locked_states = ('closed',)
    _iso_locked_fields = ('date', 'chair_id', 'attendee_ids', 'kpi_snapshot', 'minutes')

    name = fields.Char(default='New', copy=False, readonly=True, tracking=True)
    date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    chair_id = fields.Many2one('res.users', string='Chaired By', default=lambda self: self.env.user)
    attendee_ids = fields.Many2many('res.users', string='Attendees', tracking=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('held', 'Held'),
        ('closed', 'Closed'),
    ], default='draft', required=True, tracking=True)

    kpi_snapshot = fields.Html(string='KPI Snapshot', readonly=True)
    minutes = fields.Text(string='Meeting Minutes', tracking=True)
    next_review_date = fields.Date()

    action_task_ids = fields.One2many('project.task', 'iso_review_id', string='Follow-up Actions')
    action_task_count = fields.Integer(compute='_compute_action_task_count')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('action_task_ids')
    def _compute_action_task_count(self):
        for review in self:
            review.action_task_count = len(review.action_task_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('iso.management.review') or 'New'
        return super().create(vals_list)

    def action_pull_snapshot(self):
        for review in self:
            if review.state != 'draft' and review.kpi_snapshot:
                raise UserError(_(
                    'The KPI snapshot of %s was captured when the review was held and is kept as '
                    'the record of what management reviewed. Reset the review to draft to capture '
                    'a new one.', review.name))
            data = self.env['iso.ncr'].get_dashboard_data(period='6m')
            rows = [
                (_('Open NCRs'), data['open_ncrs']),
                (_('Critical Open NCRs'), data['critical_open']),
                (_('CAPA Overdue for Verification'), data['overdue_capas']),
                (_('Audits Due / In Progress'), '%s / %s' % (data['audits_due'], data['audits_in_progress'])),
                (_('Documents Due Review'), data['docs_review_due']),
                (_('NCR Closure Rate (6mo)'), '%s%%' % data['compliance_rate']),
                (_('High/Critical Open Risks'), data['open_risks_high']),
                (_('Objectives Off Track'), data['objectives_off_track']),
                (_('Overdue Customer Complaints'), data['overdue_complaints']),
                (_('Equipment Overdue Calibration'), data['equipment_overdue']),
                (_('Cost of Quality (6mo)'), '%s%s' % (data['currency_symbol'], data['total_copq'])),
            ]
            if data.get('training_rate') is not None:
                rows.append((_('Document Training Completion'), '%s%% (%s pending)' % (
                    data['training_rate'], data['training_pending'])))
            for standard in data.get('readiness') or []:
                rows.append((_('Certification Readiness: %s', standard['label']), _(
                    '%(pct)s%% ready (%(ready)s ready, %(partial)s partial, %(gap)s gaps of %(total)s clauses)',
                    **standard)))
            html = ['<table class="table table-sm">']
            for label, value in rows:
                html.append('<tr><td><strong>%s</strong></td><td>%s</td></tr>' % (label, value))
            html.append('</table>')
            review.kpi_snapshot = ''.join(html)

    def action_hold(self):
        for review in self:
            if not review.kpi_snapshot:
                review.action_pull_snapshot()
        self.write({'state': 'held'})

    def action_close(self):
        signature = self._iso_request_signature('action_close', 'close')
        if signature:
            return signature
        self._iso_workflow_write({'state': 'closed'})
        self._iso_log('close')

    def action_reset_draft(self):
        self._iso_check_optional_reopen_rights()
        closed = self.filtered(lambda r: r.state == 'closed')
        if closed:
            signature = self._iso_request_signature('action_reset_draft', 'reopen', reason_required=True)
            if signature:
                return signature
        for review in closed:
            review.message_post(body=_('Closed management review reopened by %s.', self.env.user.name))
        self._iso_workflow_write({'state': 'draft'})
        closed._iso_log('reopen')

    def action_create_action_task(self):
        self.ensure_one()
        task = self.env['project.task'].create({
            'name': '%s - Follow-up Action' % self.name,
            'iso_review_id': self.id,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Follow-up Action'),
            'res_model': 'project.task',
            'view_mode': 'form',
            'res_id': task.id,
        }

    def action_view_action_tasks(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Follow-up Actions'),
            'res_model': 'project.task',
            'view_mode': 'list,form',
            'domain': [('iso_review_id', '=', self.id)],
            'context': {'default_iso_review_id': self.id},
        }
