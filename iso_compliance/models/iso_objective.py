# -*- coding: utf-8 -*-

from odoo import api, fields, models


class IsoObjective(models.Model):
    _name = 'iso.objective'
    _description = 'ISO Quality Objective'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'iso.lock.mixin', 'iso.signature.mixin']
    _order = 'year desc, name'

    # an achieved/missed verdict is a management-review input; its basis must not drift
    _iso_signable_methods = ('action_mark_achieved', 'action_mark_missed', 'action_reset_draft')
    _iso_locked_states = ('achieved', 'missed')
    _iso_locked_fields = ('name', 'clause_id', 'year', 'kpi_name', 'unit', 'direction',
                          'target_value', 'actual_value')

    name = fields.Char(string='Objective', required=True, tracking=True)
    clause_id = fields.Many2one('iso.standard.clause', string='Clause')
    year = fields.Integer(default=lambda self: fields.Date.context_today(self).year, required=True)
    description = fields.Text()
    kpi_name = fields.Char(string='KPI / Measure', help='What is being measured, e.g. "On-time delivery rate"')
    unit = fields.Char(default='%', help='Unit of measure, e.g. %, days, count')
    direction = fields.Selection([
        ('maximize', 'Higher is better'),
        ('minimize', 'Lower is better'),
    ], default='maximize', required=True, string='Target Direction',
        help='Higher is better: e.g. on-time delivery rate. Lower is better: e.g. defect rate, '
             'complaints per month, days to close an NCR.')
    target_value = fields.Float(default=100.0)
    actual_value = fields.Float()
    progress = fields.Float(compute='_compute_progress', string='Progress (%)')
    responsible_id = fields.Many2one('res.users', string='Owner', default=lambda self: self.env.user)
    due_date = fields.Date()
    state = fields.Selection([
        ('draft', 'Draft'),
        ('in_progress', 'In Progress'),
        ('achieved', 'Achieved'),
        ('missed', 'Missed'),
    ], default='draft', required=True, tracking=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('actual_value', 'target_value', 'direction')
    def _compute_progress(self):
        for obj in self:
            if obj.direction == 'minimize':
                # 100% means the target ceiling is met; beating it (lower actual) goes above 100%
                if obj.actual_value > 0:
                    obj.progress = obj.target_value / obj.actual_value * 100
                else:
                    obj.progress = 100.0 if obj.target_value >= 0 else 0.0
            else:
                obj.progress = (obj.actual_value / obj.target_value * 100) if obj.target_value else 0.0

    def action_start(self):
        self.write({'state': 'in_progress'})

    def action_mark_achieved(self):
        signature = self._iso_request_signature('action_mark_achieved', 'close')
        if signature:
            return signature
        self._iso_workflow_write({'state': 'achieved'})
        self._iso_log('close')

    def action_mark_missed(self):
        signature = self._iso_request_signature('action_mark_missed', 'close')
        if signature:
            return signature
        self._iso_workflow_write({'state': 'missed'})
        self._iso_log('close')

    def action_reset_draft(self):
        self._iso_check_optional_reopen_rights()
        finished = self.filtered(lambda o: o.state in self._iso_locked_states)
        if finished:
            signature = self._iso_request_signature('action_reset_draft', 'reopen', reason_required=True)
            if signature:
                return signature
        self._iso_workflow_write({'state': 'draft'})
        finished._iso_log('reopen')
