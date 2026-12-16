# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class IsoSupplierEvaluation(models.Model):
    _name = 'iso.supplier.evaluation'
    _description = 'ISO Supplier Quality Evaluation'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'iso.lock.mixin', 'iso.signature.mixin']
    _order = 'date desc, id desc'
    _rec_name = 'partner_id'

    _iso_signable_methods = ('action_complete', 'action_reset_draft')
    _iso_locked_states = ('done',)
    _iso_locked_fields = ('partner_id', 'date', 'evaluator_id', 'quality_score', 'delivery_score',
                          'responsiveness_score', 'notes')

    partner_id = fields.Many2one('res.partner', string='Supplier', required=True)
    date = fields.Date(default=fields.Date.context_today)
    evaluator_id = fields.Many2one('res.users', default=lambda self: self.env.user)
    quality_score = fields.Integer(string='Quality (0-100)', default=80)
    delivery_score = fields.Integer(string='On-Time Delivery (0-100)', default=80)
    responsiveness_score = fields.Integer(string='Responsiveness (0-100)', default=80)
    overall_score = fields.Float(compute='_compute_overall_score', store=True)
    notes = fields.Text()
    state = fields.Selection([
        ('draft', 'Draft'),
        ('done', 'Completed'),
    ], default='draft', required=True, tracking=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('quality_score', 'delivery_score', 'responsiveness_score')
    def _compute_overall_score(self):
        for rec in self:
            rec.overall_score = (rec.quality_score + rec.delivery_score + rec.responsiveness_score) / 3.0

    @api.constrains('quality_score', 'delivery_score', 'responsiveness_score')
    def _check_scores(self):
        for rec in self:
            for fname in ('quality_score', 'delivery_score', 'responsiveness_score'):
                if not 0 <= rec[fname] <= 100:
                    raise ValidationError(_('%s must be between 0 and 100.', rec._fields[fname].string))

    def action_complete(self):
        signature = self._iso_request_signature('action_complete', 'complete')
        if signature:
            return signature
        self._iso_workflow_write({'state': 'done'})
        self._iso_log('complete')

    def action_reset_draft(self):
        self._iso_check_optional_reopen_rights()
        done = self.filtered(lambda e: e.state == 'done')
        if done:
            signature = self._iso_request_signature('action_reset_draft', 'reopen', reason_required=True)
            if signature:
                return signature
        self._iso_workflow_write({'state': 'draft'})
        done._iso_log('reopen')


class ResPartner(models.Model):
    _inherit = 'res.partner'

    iso_qualified_supplier = fields.Boolean(string='ISO Qualified Supplier')
    iso_evaluation_ids = fields.One2many('iso.supplier.evaluation', 'partner_id', string='Quality Evaluations')
    iso_evaluation_count = fields.Integer(compute='_compute_iso_evaluation_stats')
    iso_average_score = fields.Float(compute='_compute_iso_evaluation_stats', string='Average Quality Score')
    iso_ncr_ids = fields.One2many('iso.ncr', 'partner_id', string='Non-Conformances')
    iso_ncr_count = fields.Integer(compute='_compute_iso_evaluation_stats')

    @api.depends('iso_evaluation_ids.overall_score', 'iso_ncr_ids')
    def _compute_iso_evaluation_stats(self):
        for partner in self:
            evaluations = partner.iso_evaluation_ids.filtered(lambda e: e.state == 'done')
            partner.iso_evaluation_count = len(evaluations)
            partner.iso_average_score = (
                sum(evaluations.mapped('overall_score')) / len(evaluations) if evaluations else 0.0
            )
            partner.iso_ncr_count = len(partner.iso_ncr_ids)

    def action_view_iso_evaluations(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Quality Evaluations',
            'res_model': 'iso.supplier.evaluation',
            'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.id)],
            'context': {'default_partner_id': self.id},
        }

    def action_view_iso_ncrs(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Non-Conformances',
            'res_model': 'iso.ncr',
            'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.id)],
            'context': {'default_partner_id': self.id, 'default_source': 'supplier'},
        }
