# -*- coding: utf-8 -*-

from odoo import api, fields, models


class IsoAuditProgramme(models.Model):
    _name = 'iso.audit.programme'
    _description = 'ISO Audit Programme'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'year desc, name'

    name = fields.Char(required=True)
    year = fields.Integer(default=lambda self: fields.Date.context_today(self).year, required=True)
    responsible_id = fields.Many2one('res.users', string='Programme Owner',
                                      default=lambda self: self.env.user)
    description = fields.Text()
    state = fields.Selection([
        ('draft', 'Draft'),
        ('active', 'Active'),
        ('closed', 'Closed'),
    ], default='draft', required=True, tracking=True)
    audit_ids = fields.One2many('iso.audit', 'programme_id', string='Planned Audits')
    audit_count = fields.Integer(compute='_compute_audit_stats')
    completed_count = fields.Integer(compute='_compute_audit_stats')
    completion_rate = fields.Float(compute='_compute_audit_stats', string='Completion Rate (%)')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('audit_ids.state')
    def _compute_audit_stats(self):
        for programme in self:
            audits = programme.audit_ids
            programme.audit_count = len(audits)
            done = audits.filtered(lambda a: a.state == 'done')
            programme.completed_count = len(done)
            programme.completion_rate = (len(done) / len(audits) * 100) if audits else 0.0

    def action_activate(self):
        self.write({'state': 'active'})

    def action_close(self):
        self.write({'state': 'closed'})

    def action_reset_draft(self):
        self.write({'state': 'draft'})

    def action_view_audits(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Audits',
            'res_model': 'iso.audit',
            'view_mode': 'list,kanban,calendar,pivot,graph,form',
            'domain': [('programme_id', '=', self.id)],
            'context': {'default_programme_id': self.id},
        }
