# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .iso_lock_mixin import iso_value_changed
from .iso_standard_clause import STANDARDS, default_standard


class IsoAudit(models.Model):
    _name = 'iso.audit'
    _description = 'ISO Audit'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'iso.lock.mixin', 'iso.signature.mixin']
    _order = 'date_scheduled desc, id desc'

    _iso_signable_methods = ('action_done', 'action_reopen')
    _iso_locked_states = ('done',)
    _iso_locked_fields = (
        'audit_type', 'template_id', 'scope', 'standard', 'auditor_id', 'auditee_ids',
        'date_scheduled', 'date_start', 'date_end',
    )

    name = fields.Char(default='New', copy=False, readonly=True, tracking=True)
    audit_type = fields.Selection([
        ('internal', 'Internal Audit'),
        ('external', 'External / Certification Audit'),
        ('supplier', 'Supplier Audit'),
    ], default='internal', required=True, tracking=True)
    template_id = fields.Many2one('iso.audit.template', string='Checklist Template')
    programme_id = fields.Many2one('iso.audit.programme', string='Audit Programme')
    scope = fields.Text(tracking=True)
    standard = fields.Selection(STANDARDS, default=lambda self: default_standard(self.env), required=True, tracking=True)
    auditor_id = fields.Many2one('res.users', string='Lead Auditor',
                                  default=lambda self: self.env.user, tracking=True)
    auditee_ids = fields.Many2many('res.users', string='Auditees')
    date_scheduled = fields.Date(default=fields.Date.context_today, tracking=True)
    date_start = fields.Datetime()
    date_end = fields.Datetime()
    state = fields.Selection([
        ('draft', 'Draft'),
        ('scheduled', 'Scheduled'),
        ('in_progress', 'In Progress'),
        ('done', 'Done'),
        ('cancelled', 'Cancelled'),
    ], default='draft', required=True, tracking=True)
    line_ids = fields.One2many('iso.audit.line', 'audit_id', string='Checklist')
    line_count = fields.Integer(compute='_compute_line_stats')
    non_conformity_count = fields.Integer(compute='_compute_line_stats')
    compliance_rate = fields.Float(compute='_compute_line_stats', string='Compliance Rate (%)')
    ncr_ids = fields.One2many('iso.ncr', 'audit_id', string='Non-Conformances')
    ncr_count = fields.Integer(compute='_compute_ncr_count')
    color = fields.Integer(string='Color Index')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('line_ids.result')
    def _compute_line_stats(self):
        for audit in self:
            lines = audit.line_ids
            total = len(lines)
            audit.line_count = total
            audit.non_conformity_count = len(lines.filtered(lambda l: l.result == 'non_conformity'))
            scored = lines.filtered(lambda l: l.result in ('compliant', 'non_conformity'))
            compliant = scored.filtered(lambda l: l.result == 'compliant')
            audit.compliance_rate = (len(compliant) / len(scored) * 100) if scored else 0.0

    @api.depends('ncr_ids')
    def _compute_ncr_count(self):
        for audit in self:
            audit.ncr_count = len(audit.ncr_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('iso.audit') or 'New'
        return super().create(vals_list)

    def action_load_template(self):
        self.ensure_one()
        if not self.template_id:
            raise UserError(_('Select a checklist template first.'))
        self.line_ids.unlink()
        lines = []
        for tline in self.template_id.line_ids:
            lines.append((0, 0, {
                'sequence': tline.sequence,
                'clause_id': tline.clause_id.id,
                'question': tline.question,
            }))
        self.line_ids = lines

    @api.onchange('template_id')
    def _onchange_template_id_standard(self):
        if self.template_id:
            self.standard = self.template_id.standard

    def action_confirm(self):
        self.write({'state': 'scheduled'})

    def action_start(self):
        self.write({'state': 'in_progress', 'date_start': fields.Datetime.now()})

    def action_done(self):
        for audit in self:
            if any(line.result == 'none' for line in audit.line_ids):
                raise UserError(_('All checklist lines must be scored before closing the audit.'))
        signature = self._iso_request_signature('action_done', 'complete')
        if signature:
            return signature
        self._iso_workflow_write({'state': 'done', 'date_end': fields.Datetime.now()})
        self._iso_log('complete')

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset_draft(self):
        self.write({'state': 'draft'})

    def action_reopen(self):
        self._iso_check_reopen_rights()
        signature = self._iso_request_signature('action_reopen', 'reopen', reason_required=True)
        if signature:
            return signature
        done = self.filtered(lambda a: a.state == 'done')
        for audit in done:
            audit.message_post(body=_('Completed audit reopened by %s; its checklist is editable again until it is re-closed.',
                                      self.env.user.name))
        done._iso_workflow_write({'state': 'in_progress'})
        done._iso_log('reopen')

    def _iso_fingerprint_extra(self):
        return [(line.sequence, line.clause_id.id, line.question, line.result, line.notes or '')
                for line in self.line_ids.sorted(lambda l: (l.sequence, l.id))]

    def action_view_ncrs(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Non-Conformances'),
            'res_model': 'iso.ncr',
            'view_mode': 'list,form',
            'domain': [('audit_id', '=', self.id)],
            'context': {'default_audit_id': self.id, 'default_source': 'audit'},
        }


class IsoAuditLine(models.Model):
    _name = 'iso.audit.line'
    _description = 'ISO Audit Checklist Line'
    _order = 'sequence, id'

    # the audit's findings are frozen once it is done; evidence files and the link to a
    # generated NCR stay writable so follow-up can still be filed against a closed audit
    _iso_locked_fields = ('sequence', 'clause_id', 'question', 'result', 'notes')

    audit_id = fields.Many2one('iso.audit', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    clause_id = fields.Many2one('iso.standard.clause', string='Clause')
    question = fields.Char(required=True)
    result = fields.Selection([
        ('none', 'Not Scored'),
        ('compliant', 'Compliant'),
        ('non_conformity', 'Non-Conformity'),
        ('observation', 'Observation'),
        ('na', 'Not Applicable'),
    ], default='none', required=True)
    notes = fields.Text()
    ncr_id = fields.Many2one('iso.ncr', string='Generated NCR', readonly=True, copy=False)
    attachment_ids = fields.Many2many('ir.attachment', 'iso_audit_line_ir_attachments_rel',
                                       'audit_line_id', 'attachment_id', string='Evidence')

    def _iso_locked_lines(self):
        Audit = self.env['iso.audit']
        if not Audit._iso_lock_enabled():
            return self.browse()
        return self.filtered(lambda l: l.audit_id._iso_is_record_locked())

    def _iso_raise_locked(self, lines):
        raise UserError(_(
            'The checklist of %s is locked because the audit is done. Reopen the audit first; '
            'the change will then be recorded in its history.',
            ', '.join(lines.audit_id.mapped('display_name')),
        ))

    @api.model_create_multi
    def create(self, vals_list):
        Audit = self.env['iso.audit']
        if Audit._iso_lock_enabled():
            audits = Audit.browse({vals['audit_id'] for vals in vals_list if vals.get('audit_id')})
            locked = audits.filtered(lambda a: a._iso_is_record_locked())
            if locked:
                raise UserError(_(
                    'The checklist of %s is locked because the audit is done. Reopen the audit first.',
                    ', '.join(locked.mapped('display_name')),
                ))
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) & set(self._iso_locked_fields):
            changed = self._iso_locked_lines().filtered(lambda l: any(
                iso_value_changed(l, f, vals[f])
                for f in set(vals) & set(self._iso_locked_fields)
            ))
            if changed:
                self._iso_raise_locked(changed)
        return super().write(vals)

    def unlink(self):
        locked = self._iso_locked_lines()
        if locked:
            self._iso_raise_locked(locked)
        return super().unlink()

    def action_open_evidence(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Evidence'),
            'res_model': 'iso.audit.line',
            'res_id': self.id,
            'view_mode': 'form',
            'view_id': self.env.ref('iso_compliance.view_iso_audit_line_evidence_form').id,
            'target': 'new',
        }

    def action_generate_ncr(self):
        self.ensure_one()
        if self.ncr_id:
            raise UserError(_('An NCR was already generated for this checklist line.'))
        if self.result != 'non_conformity':
            raise UserError(_('Only lines marked as Non-Conformity can generate an NCR.'))
        ncr = self.env['iso.ncr'].create({
            'source': 'audit',
            'audit_id': self.audit_id.id,
            'clause_id': self.clause_id.id,
            'description': '%s\n\n%s' % (self.question, self.notes or ''),
            'detected_by': self.audit_id.auditor_id.id,
        })
        self.ncr_id = ncr.id
        return {
            'type': 'ir.actions.act_window',
            'name': _('Non-Conformance Report'),
            'res_model': 'iso.ncr',
            'view_mode': 'form',
            'res_id': ncr.id,
        }
