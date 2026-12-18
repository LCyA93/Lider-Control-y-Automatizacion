# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class IsoNcr(models.Model):
    _name = 'iso.ncr'
    _description = 'Non-Conformance Report'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'iso.lock.mixin', 'iso.signature.mixin']
    _order = 'date_detected desc, id desc'

    _iso_signable_methods = ('action_close', 'action_reopen')
    _iso_locked_states = ('closed',)
    _iso_locked_fields = (
        'source', 'audit_id', 'clause_id', 'partner_id', 'related_record', 'description',
        'severity', 'detected_by', 'date_detected', 'department', 'containment_action',
        'five_why_1', 'five_why_2', 'five_why_3', 'five_why_4', 'five_why_5', 'root_cause',
        'cost_category', 'cost_estimate', 'currency_id',
    )

    name = fields.Char(default='New', copy=False, readonly=True, tracking=True)
    source = fields.Selection([
        ('audit', 'Audit Finding'),
        ('complaint', 'Customer Complaint'),
        ('internal', 'Internal Detection'),
        ('supplier', 'Supplier Issue'),
        ('customer', 'Customer Return'),
    ], default='internal', required=True, tracking=True)
    audit_id = fields.Many2one('iso.audit', string='Related Audit')
    clause_id = fields.Many2one('iso.standard.clause', string='Clause', tracking=True)
    partner_id = fields.Many2one('res.partner', string='Supplier/Customer',
                                  help='Supplier or customer this non-conformance relates to, if any.')
    related_record = fields.Reference(selection=[
        ('sale.order', 'Sales Order'),
        ('purchase.order', 'Purchase Order'),
        ('stock.picking', 'Transfer'),
        ('mrp.production', 'Manufacturing Order'),
    ], string='Related Record',
        help='Business document this non-conformance originated from, if any.')
    description = fields.Text(required=True, tracking=True)
    severity = fields.Selection([
        ('minor', 'Minor'),
        ('major', 'Major'),
        ('critical', 'Critical'),
    ], default='minor', required=True, tracking=True)
    detected_by = fields.Many2one('res.users', default=lambda self: self.env.user)
    date_detected = fields.Date(default=fields.Date.context_today)
    department = fields.Char()
    responsible_id = fields.Many2one('res.users', string='Responsible', tracking=True)
    deadline_date = fields.Date()
    containment_action = fields.Text(string='Immediate Containment Action', tracking=True)

    five_why_1 = fields.Char(string='Why? (1)', tracking=True)
    five_why_2 = fields.Char(string='Why? (2)', tracking=True)
    five_why_3 = fields.Char(string='Why? (3)', tracking=True)
    five_why_4 = fields.Char(string='Why? (4)', tracking=True)
    five_why_5 = fields.Char(string='Why? (5)', tracking=True)
    root_cause = fields.Text(string='Root Cause Conclusion', tracking=True)

    state = fields.Selection([
        ('open', 'Open'),
        ('investigating', 'Investigating'),
        ('action_planned', 'Action Planned'),
        ('verifying', 'Verifying Effectiveness'),
        ('closed', 'Closed'),
    ], default='open', required=True, tracking=True)

    attachment_ids = fields.Many2many('ir.attachment', 'iso_ncr_ir_attachments_rel',
                                       'ncr_id', 'attachment_id', string='Evidence')
    capa_ids = fields.One2many('iso.capa', 'ncr_id', string='CAPA')
    capa_count = fields.Integer(compute='_compute_capa_count')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    cost_category = fields.Selection([
        ('prevention', 'Prevention Cost'),
        ('appraisal', 'Appraisal Cost'),
        ('internal_failure', 'Internal Failure Cost'),
        ('external_failure', 'External Failure Cost'),
    ], default='internal_failure', string='Cost of Quality Category')
    cost_estimate = fields.Monetary(string='Estimated Cost Impact', tracking=True)
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        # The selection stays a static list so other modules can still extend it with
        # selection_add; only the choices offered in the UI are narrowed to models that
        # are installed (this module does not depend on Sales, Purchase, Inventory or MRP).
        res = super().fields_get(allfields, attributes)
        desc = res.get('related_record')
        if desc and desc.get('selection'):
            desc['selection'] = [opt for opt in desc['selection'] if opt[0] in self.env]
        return res

    @api.depends('capa_ids')
    def _compute_capa_count(self):
        for ncr in self:
            ncr.capa_count = len(ncr.capa_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('iso.ncr') or 'New'
        return super().create(vals_list)

    def action_start_investigation(self):
        self.write({'state': 'investigating'})

    def action_mark_action_planned(self):
        for ncr in self:
            if not ncr.capa_ids:
                raise UserError(_('Create at least one CAPA before marking this NCR as Action Planned.'))
        self.write({'state': 'action_planned'})

    def action_start_verification(self):
        self.write({'state': 'verifying'})

    def action_close(self):
        for ncr in self:
            unverified = ncr.capa_ids.filtered(lambda c: c.state != 'closed')
            if unverified:
                raise UserError(_('All related CAPA must be closed (effectiveness verified) before closing this NCR.'))
        signature = self._iso_request_signature('action_close', 'close')
        if signature:
            return signature
        self._iso_workflow_write({'state': 'closed'})
        self._iso_log('close')

    def action_reopen(self):
        self._iso_check_optional_reopen_rights()
        closed = self.filtered(lambda n: n.state == 'closed')
        if closed:
            signature = self._iso_request_signature('action_reopen', 'reopen', reason_required=True)
            if signature:
                return signature
        for ncr in closed:
            ncr.message_post(body=_('Closed NCR reopened by %s; it is editable again until it is re-closed.',
                                    self.env.user.name))
        self._iso_workflow_write({'state': 'investigating'})
        closed._iso_log('reopen')

    def action_create_capa(self):
        self.ensure_one()
        capa = self.env['iso.capa'].create({
            'ncr_id': self.id,
            'responsible_id': self.responsible_id.id or self.env.user.id,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Corrective / Preventive Action'),
            'res_model': 'iso.capa',
            'view_mode': 'form',
            'res_id': capa.id,
        }

    def action_view_capas(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('CAPA'),
            'res_model': 'iso.capa',
            'view_mode': 'list,form',
            'domain': [('ncr_id', '=', self.id)],
            'context': {'default_ncr_id': self.id},
        }
