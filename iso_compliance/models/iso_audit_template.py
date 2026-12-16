# -*- coding: utf-8 -*-

from odoo import api, fields, models

from .iso_standard_clause import STANDARDS, default_standard


class IsoAuditTemplate(models.Model):
    _name = 'iso.audit.template'
    _description = 'ISO Audit Checklist Template'
    _order = 'name'

    name = fields.Char(required=True)
    standard = fields.Selection(STANDARDS, default=lambda self: default_standard(self.env), required=True)
    description = fields.Text()
    line_ids = fields.One2many('iso.audit.template.line', 'template_id', string='Checklist Questions', copy=True)
    line_count = fields.Integer(compute='_compute_line_count')
    active = fields.Boolean(default=True)

    @api.depends('line_ids')
    def _compute_line_count(self):
        for template in self:
            template.line_count = len(template.line_ids)


class IsoAuditTemplateLine(models.Model):
    _name = 'iso.audit.template.line'
    _description = 'ISO Audit Checklist Template Line'
    _order = 'sequence, id'

    template_id = fields.Many2one('iso.audit.template', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    clause_id = fields.Many2one('iso.standard.clause', string='Clause')
    question = fields.Char(required=True)
