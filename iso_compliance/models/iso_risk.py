# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class IsoRisk(models.Model):
    _name = 'iso.risk'
    _description = 'ISO Risk / Opportunity Register Entry'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'iso.lock.mixin', 'iso.signature.mixin']
    _order = 'risk_score desc, id desc'

    _iso_signable_methods = ('action_close', 'action_reopen')
    _iso_locked_states = ('closed',)
    _iso_locked_fields = ('title', 'category', 'clause_id', 'source', 'description',
                          'likelihood', 'impact', 'treatment_plan')

    name = fields.Char(default='New', copy=False, readonly=True, tracking=True)
    title = fields.Char(required=True, tracking=True)
    category = fields.Selection([
        ('risk', 'Risk'),
        ('opportunity', 'Opportunity'),
    ], default='risk', required=True, tracking=True)
    clause_id = fields.Many2one('iso.standard.clause', string='Clause')
    source = fields.Selection([
        ('process', 'Process'),
        ('audit', 'Audit Finding'),
        ('external', 'External Factor'),
        ('strategic', 'Strategic Planning'),
        ('other', 'Other'),
    ], default='process', required=True)
    description = fields.Text()

    likelihood = fields.Selection([
        ('1', 'Rare'),
        ('2', 'Unlikely'),
        ('3', 'Possible'),
        ('4', 'Likely'),
        ('5', 'Almost Certain'),
    ], default='3', required=True, tracking=True)
    impact = fields.Selection([
        ('1', 'Negligible'),
        ('2', 'Minor'),
        ('3', 'Moderate'),
        ('4', 'Major'),
        ('5', 'Severe'),
    ], default='3', required=True, tracking=True)
    risk_score = fields.Integer(compute='_compute_risk_score', store=True)
    risk_level = fields.Selection([
        ('low', 'Low'),
        ('medium', 'Medium'),
        ('high', 'High'),
        ('critical', 'Critical'),
    ], compute='_compute_risk_score', store=True)

    treatment_plan = fields.Text(string='Treatment / Response Plan')
    responsible_id = fields.Many2one('res.users', string='Owner', default=lambda self: self.env.user)
    review_date = fields.Date(string='Next Review Date')
    task_ids = fields.One2many('project.task', 'iso_risk_id', string='Treatment Tasks')
    task_count = fields.Integer(compute='_compute_task_count')

    state = fields.Selection([
        ('identified', 'Identified'),
        ('assessed', 'Assessed'),
        ('treating', 'Treating'),
        ('monitoring', 'Monitoring'),
        ('closed', 'Closed'),
    ], default='identified', required=True, tracking=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('likelihood', 'impact')
    def _compute_risk_score(self):
        for risk in self:
            score = int(risk.likelihood) * int(risk.impact)
            risk.risk_score = score
            if score >= 15:
                risk.risk_level = 'critical'
            elif score >= 9:
                risk.risk_level = 'high'
            elif score >= 4:
                risk.risk_level = 'medium'
            else:
                risk.risk_level = 'low'

    @api.depends('task_ids')
    def _compute_task_count(self):
        for risk in self:
            risk.task_count = len(risk.task_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('iso.risk') or 'New'
        return super().create(vals_list)

    def action_assess(self):
        self.write({'state': 'assessed'})

    def action_start_treating(self):
        self.write({'state': 'treating'})

    def action_monitor(self):
        self.write({'state': 'monitoring'})

    def action_close(self):
        signature = self._iso_request_signature('action_close', 'close')
        if signature:
            return signature
        self._iso_workflow_write({'state': 'closed'})
        self._iso_log('close')

    def action_reopen(self):
        self._iso_check_optional_reopen_rights()
        closed = self.filtered(lambda r: r.state == 'closed')
        if closed:
            signature = self._iso_request_signature('action_reopen', 'reopen', reason_required=True)
            if signature:
                return signature
        self._iso_workflow_write({'state': 'identified'})
        closed._iso_log('reopen')

    def action_create_task(self):
        self.ensure_one()
        task = self.env['project.task'].create({
            'name': '%s - Treatment' % self.name,
            'iso_risk_id': self.id,
            'user_ids': [(6, 0, [self.responsible_id.id])] if self.responsible_id else False,
            'date_deadline': self.review_date,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Treatment Task'),
            'res_model': 'project.task',
            'view_mode': 'form',
            'res_id': task.id,
        }

    def action_view_tasks(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Treatment Tasks'),
            'res_model': 'project.task',
            'view_mode': 'list,form',
            'domain': [('iso_risk_id', '=', self.id)],
            'context': {'default_iso_risk_id': self.id},
        }
