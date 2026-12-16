# -*- coding: utf-8 -*-

from odoo import fields, models


class ProjectTask(models.Model):
    _inherit = 'project.task'

    iso_capa_id = fields.Many2one('iso.capa', string='Related CAPA', ondelete='set null')
    iso_risk_id = fields.Many2one('iso.risk', string='Related Risk/Opportunity', ondelete='set null')
    iso_review_id = fields.Many2one('iso.management.review', string='Related Management Review', ondelete='set null')
