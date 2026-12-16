# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .iso_reminder import schedule_reminder_once


class IsoCapa(models.Model):
    _name = 'iso.capa'
    _description = 'Corrective / Preventive Action (CAPA)'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'iso.lock.mixin', 'iso.signature.mixin']
    _order = 'id desc'

    _iso_signable_methods = ('action_verify_effective', 'action_verify_ineffective', 'action_reopen')
    _iso_locked_states = ('closed',)
    _iso_locked_fields = (
        'ncr_id', 'capa_type', 'description', 'planned_date', 'date_implemented',
        'effectiveness_verified', 'effectiveness_notes', 'verified_by', 'verified_date',
        'cost_estimate', 'currency_id',
    )

    name = fields.Char(default='New', copy=False, readonly=True, tracking=True)
    ncr_id = fields.Many2one('iso.ncr', string='Non-Conformance', required=True, ondelete='cascade')
    capa_type = fields.Selection([
        ('corrective', 'Corrective Action'),
        ('preventive', 'Preventive Action'),
        ('both', 'Corrective & Preventive'),
    ], default='corrective', required=True, tracking=True)
    description = fields.Text(tracking=True)
    responsible_id = fields.Many2one('res.users', string='Responsible',
                                      default=lambda self: self.env.user, tracking=True)
    planned_date = fields.Date(tracking=True)
    task_ids = fields.One2many('project.task', 'iso_capa_id', string='Action Tasks')
    attachment_ids = fields.Many2many('ir.attachment', 'iso_capa_ir_attachments_rel',
                                       'capa_id', 'attachment_id', string='Evidence')
    task_count = fields.Integer(compute='_compute_task_count')

    state = fields.Selection([
        ('draft', 'Draft'),
        ('in_progress', 'In Progress'),
        ('pending_verification', 'Pending Effectiveness Verification'),
        ('closed', 'Closed'),
    ], default='draft', required=True, tracking=True)

    date_implemented = fields.Date(string='Implementation Date', tracking=True)
    effectiveness_check_date = fields.Date(compute='_compute_effectiveness_check_date', store=True)
    effectiveness_verified = fields.Boolean(default=False, tracking=True)
    cost_estimate = fields.Monetary(string='Estimated Cost of Action')
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    effectiveness_notes = fields.Text(tracking=True)
    verified_by = fields.Many2one('res.users', readonly=True)
    verified_date = fields.Date(readonly=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('task_ids')
    def _compute_task_count(self):
        for capa in self:
            capa.task_count = len(capa.task_ids)

    @api.model
    def _get_effectiveness_days(self):
        return int(self.env['ir.config_parameter'].sudo().get_param(
            'iso_compliance.capa_effectiveness_days', default='30'))

    @api.depends('date_implemented')
    def _compute_effectiveness_check_date(self):
        days = self._get_effectiveness_days()
        for capa in self:
            capa.effectiveness_check_date = (
                capa.date_implemented + timedelta(days=days) if capa.date_implemented else False
            )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('iso.capa') or 'New'
        return super().create(vals_list)

    def action_start(self):
        self.write({'state': 'in_progress'})

    def action_mark_implemented(self):
        for capa in self:
            if not capa.description:
                raise UserError(_('Describe the corrective/preventive action before marking it implemented.'))
        self.write({'state': 'pending_verification', 'date_implemented': fields.Date.context_today(self)})

    def _check_pending_verification(self):
        not_ready = self.filtered(lambda c: c.state != 'pending_verification')
        if not_ready:
            raise UserError(_(
                'Only an implemented CAPA can be verified. Mark %s as implemented first.',
                ', '.join(not_ready.mapped('name'))))

    def action_verify_effective(self):
        self._check_verification_rights()
        self._check_pending_verification()
        signature = self._iso_request_signature('action_verify_effective', 'verify_effective')
        if signature:
            return signature
        self._iso_workflow_write({
            'state': 'closed',
            'effectiveness_verified': True,
            'verified_by': self.env.user.id,
            'verified_date': fields.Date.context_today(self),
        })
        self._iso_log('verify_effective')

    def action_verify_ineffective(self):
        self._check_verification_rights()
        self._check_pending_verification()
        signature = self._iso_request_signature('action_verify_ineffective', 'verify_ineffective',
                                                reason_required=True)
        if signature:
            return signature
        self.write({
            'state': 'in_progress',
            'effectiveness_verified': False,
            'verified_by': self.env.user.id,
            'verified_date': fields.Date.context_today(self),
        })
        self._iso_log('verify_ineffective')

    def action_reopen(self):
        self._iso_check_reopen_rights()
        signature = self._iso_request_signature('action_reopen', 'reopen', reason_required=True)
        if signature:
            return signature
        for capa in self.filtered(lambda c: c.state == 'closed'):
            capa.message_post(body=_('Closed CAPA reopened by %s; it is editable again until it is re-verified.',
                                     self.env.user.name))
        closed = self.filtered(lambda c: c.state == 'closed')
        # unlock first (state is never a locked field), then clear the verification flag
        closed._iso_workflow_write({'state': 'in_progress'})
        closed.write({'effectiveness_verified': False})
        closed._iso_log('reopen')

    def _check_verification_rights(self):
        if not self.env.user.has_group('iso_compliance.group_iso_manager'):
            raise UserError(_('Only a Quality Manager can verify CAPA effectiveness.'))

    def action_create_task(self):
        self.ensure_one()
        project = self.env.ref('iso_compliance.project_quality_actions', raise_if_not_found=False)
        task = self.env['project.task'].create({
            'name': '%s - Action' % self.name,
            'iso_capa_id': self.id,
            'user_ids': [(6, 0, [self.responsible_id.id])] if self.responsible_id else False,
            'project_id': project.id if project else False,
            'date_deadline': self.planned_date,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Action Task'),
            'res_model': 'project.task',
            'view_mode': 'form',
            'res_id': task.id,
        }

    @api.model
    def _cron_check_effectiveness_due(self):
        today = fields.Date.context_today(self)
        due_capas = self.search([
            ('state', '=', 'pending_verification'),
            ('effectiveness_check_date', '<=', fields.Date.to_string(today)),
        ])
        template = self.env.ref('iso_compliance.mail_template_capa_effectiveness_due', raise_if_not_found=False)
        days = self._get_effectiveness_days()
        for capa in due_capas:
            scheduled = schedule_reminder_once(
                capa, 'iso_compliance.mail_activity_type_capa_effectiveness',
                legacy_summary='Verify CAPA effectiveness',
                summary=_('Verify CAPA effectiveness'),
                note=_('The %(days)s-day effectiveness check for %(capa)s is due.', days=days, capa=capa.name),
                user_id=capa.responsible_id.id or self.env.user.id,
            )
            if not scheduled:
                continue
            if template and capa.responsible_id.email:
                template.send_mail(capa.id, force_send=False)

    def action_view_tasks(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Action Tasks'),
            'res_model': 'project.task',
            'view_mode': 'list,form',
            'domain': [('iso_capa_id', '=', self.id)],
            'context': {'default_iso_capa_id': self.id},
        }
