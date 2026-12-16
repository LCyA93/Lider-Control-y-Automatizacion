# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import api, fields, models, _

from .iso_reminder import schedule_reminder_once


class IsoComplaint(models.Model):
    _name = 'iso.complaint'
    _description = 'ISO Customer Complaint'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_received desc, id desc'

    name = fields.Char(default='New', copy=False, readonly=True, tracking=True)
    partner_id = fields.Many2one('res.partner', string='Customer', required=True, tracking=True)
    subject = fields.Char(required=True, tracking=True)
    description = fields.Text()
    channel = fields.Selection([
        ('email', 'Email'),
        ('phone', 'Phone'),
        ('portal', 'Portal'),
        ('other', 'Other'),
    ], default='email', required=True)
    severity = fields.Selection([
        ('low', 'Low'),
        ('medium', 'Medium'),
        ('high', 'High'),
    ], default='medium', required=True, tracking=True)
    date_received = fields.Datetime(default=fields.Datetime.now, required=True)
    responsible_id = fields.Many2one('res.users', string='Responsible', default=lambda self: self.env.user)

    sla_hours = fields.Integer(string='Response SLA (hours)', compute='_compute_sla_hours', store=True, readonly=False)
    response_due_date = fields.Datetime(compute='_compute_response_due_date', store=True)
    date_responded = fields.Datetime(string='First Response Date')
    is_overdue = fields.Boolean(compute='_compute_is_overdue')

    state = fields.Selection([
        ('new', 'New'),
        ('acknowledged', 'Acknowledged'),
        ('investigating', 'Investigating'),
        ('resolved', 'Resolved'),
        ('closed', 'Closed'),
    ], default='new', required=True, tracking=True)

    ncr_id = fields.Many2one('iso.ncr', string='Escalated NCR', readonly=True, copy=False)
    resolution_notes = fields.Text()
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('date_received')
    def _compute_sla_hours(self):
        default_hours = int(self.env['ir.config_parameter'].sudo().get_param(
            'iso_compliance.complaint_sla_hours', default='48'))
        for complaint in self:
            if not complaint.sla_hours:
                complaint.sla_hours = default_hours

    @api.depends('date_received', 'sla_hours')
    def _compute_response_due_date(self):
        for complaint in self:
            if complaint.date_received:
                complaint.response_due_date = complaint.date_received + timedelta(hours=complaint.sla_hours or 48)
            else:
                complaint.response_due_date = False

    @api.depends('response_due_date', 'date_responded', 'state')
    def _compute_is_overdue(self):
        now = fields.Datetime.now()
        for complaint in self:
            complaint.is_overdue = bool(
                complaint.state in ('new', 'acknowledged')
                and not complaint.date_responded
                and complaint.response_due_date
                and complaint.response_due_date < now
            )

    @api.model
    def _iso_default_responsible(self):
        """Internal owner of complaints raised by customers (portal): the user set in
        Settings, else the first Quality Manager."""
        ICP = self.env['ir.config_parameter'].sudo()
        user_id = int(ICP.get_param('iso_compliance.complaint_responsible_id') or 0)
        user = self.env['res.users'].sudo().browse(user_id).exists() if user_id else False
        if user and user.active and not user.share:
            return user
        group = self.env.ref('iso_compliance.group_iso_manager', raise_if_not_found=False)
        managers = group.sudo().all_user_ids.filtered(lambda u: u.active and not u.share) if group else False
        return managers.sorted('id')[:1] if managers else self.env['res.users']

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if self.env.user.share and 'responsible_id' not in vals:
                # never make the customer the owner of their own complaint
                vals['responsible_id'] = self._iso_default_responsible().id or False
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('iso.complaint') or 'New'
        return super().create(vals_list)

    def action_acknowledge(self):
        for complaint in self:
            complaint.write({
                'state': 'acknowledged',
                'date_responded': complaint.date_responded or fields.Datetime.now(),
            })

    def action_start_investigation(self):
        self.write({'state': 'investigating'})

    def action_resolve(self):
        self.write({'state': 'resolved'})

    def action_close(self):
        self.write({'state': 'closed'})

    def action_reopen(self):
        self.write({'state': 'investigating'})

    def action_escalate_to_ncr(self):
        self.ensure_one()
        if self.ncr_id:
            ncr = self.ncr_id
        else:
            ncr = self.env['iso.ncr'].create({
                'source': 'complaint',
                'partner_id': self.partner_id.id,
                'description': '%s\n\n%s' % (self.subject, self.description or ''),
                'responsible_id': self.responsible_id.id,
            })
            self.ncr_id = ncr.id
        return {
            'type': 'ir.actions.act_window',
            'name': _('Non-Conformance Report'),
            'res_model': 'iso.ncr',
            'view_mode': 'form',
            'res_id': ncr.id,
        }

    @api.model
    def _cron_check_sla_breach(self):
        overdue = self.search([
            ('state', 'in', ('new', 'acknowledged')),
            ('date_responded', '=', False),
            ('response_due_date', '<', fields.Datetime.now()),
        ])
        for complaint in overdue:
            schedule_reminder_once(
                complaint, 'iso_compliance.mail_activity_type_complaint_sla',
                legacy_summary='Customer complaint SLA breached',
                summary=_('Customer complaint SLA breached'),
                note=_('%s has exceeded its %s-hour response SLA.') % (complaint.name, complaint.sla_hours),
                user_id=complaint.responsible_id.id or self.env.user.id,
            )
