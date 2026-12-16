# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .iso_lock_mixin import iso_value_changed
from .iso_reminder import schedule_reminder_once


class IsoEquipment(models.Model):
    _name = 'iso.equipment'
    _description = 'ISO Equipment / Calibration Register Entry'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    name = fields.Char(required=True, tracking=True)
    reference = fields.Char(default='New', copy=False, readonly=True, tracking=True)
    category = fields.Selection([
        ('measuring_device', 'Measuring Device'),
        ('tool', 'Tool'),
        ('instrument', 'Instrument'),
        ('other', 'Other'),
    ], default='measuring_device', required=True)
    serial_number = fields.Char()
    location = fields.Char()
    responsible_id = fields.Many2one('res.users', string='Owner', default=lambda self: self.env.user)

    calibration_frequency_days = fields.Integer(default=365, required=True)
    last_calibration_date = fields.Date(compute='_compute_last_calibration_date', store=True)
    next_calibration_date = fields.Date(compute='_compute_next_calibration_date', store=True)
    calibration_status = fields.Selection([
        ('ok', 'OK'),
        ('due_soon', 'Due Soon'),
        ('overdue', 'Overdue'),
    ], compute='_compute_calibration_status')

    calibration_ids = fields.One2many('iso.equipment.calibration', 'equipment_id', string='Calibration History')
    calibration_count = fields.Integer(compute='_compute_calibration_count')

    state = fields.Selection([
        ('active', 'Active'),
        ('out_of_service', 'Out of Service'),
        ('retired', 'Retired'),
    ], default='active', required=True, tracking=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('calibration_ids.date', 'calibration_ids.result')
    def _compute_last_calibration_date(self):
        for equipment in self:
            passed = equipment.calibration_ids.filtered(lambda c: c.result == 'pass')
            equipment.last_calibration_date = max(passed.mapped('date')) if passed else False

    @api.depends('last_calibration_date', 'calibration_frequency_days')
    def _compute_next_calibration_date(self):
        for equipment in self:
            if equipment.last_calibration_date:
                equipment.next_calibration_date = equipment.last_calibration_date + timedelta(
                    days=equipment.calibration_frequency_days or 365)
            else:
                equipment.next_calibration_date = False

    @api.depends('next_calibration_date', 'calibration_ids.result', 'calibration_ids.date')
    def _compute_calibration_status(self):
        today = fields.Date.context_today(self)
        alert_days = int(self.env['ir.config_parameter'].sudo().get_param(
            'iso_compliance.equipment_calibration_alert_days', default='15'))
        for equipment in self:
            # a freshly-created child isn't guaranteed to come back in '_order' from the
            # cached one2many, so sort explicitly to find the most recent attempt overall -
            # a fail there must flag the equipment immediately, even if an earlier attempt passed.
            latest = equipment.calibration_ids.sorted(key=lambda c: (c.date or today, c.id))[-1:]
            if latest and latest.result == 'fail':
                equipment.calibration_status = 'overdue'
                continue
            if not equipment.next_calibration_date:
                equipment.calibration_status = 'overdue'
            elif equipment.next_calibration_date < today:
                equipment.calibration_status = 'overdue'
            elif equipment.next_calibration_date <= today + timedelta(days=alert_days):
                equipment.calibration_status = 'due_soon'
            else:
                equipment.calibration_status = 'ok'

    @api.depends('calibration_ids')
    def _compute_calibration_count(self):
        for equipment in self:
            equipment.calibration_count = len(equipment.calibration_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('reference', 'New') == 'New':
                vals['reference'] = self.env['ir.sequence'].next_by_code('iso.equipment') or 'New'
        return super().create(vals_list)

    def action_set_out_of_service(self):
        self.write({'state': 'out_of_service'})

    def action_set_active(self):
        self.write({'state': 'active'})

    def action_retire(self):
        self.write({'state': 'retired'})

    @api.model
    def _cron_check_calibration_due(self):
        today = fields.Date.context_today(self)
        alert_days = int(self.env['ir.config_parameter'].sudo().get_param(
            'iso_compliance.equipment_calibration_alert_days', default='15'))
        alert_date = today + timedelta(days=alert_days)
        due = self.search([
            ('state', '=', 'active'),
            '|', ('next_calibration_date', '=', False),
            ('next_calibration_date', '<=', fields.Date.to_string(alert_date)),
        ])
        for equipment in due:
            schedule_reminder_once(
                equipment, 'iso_compliance.mail_activity_type_calibration_due',
                legacy_summary='Equipment calibration due',
                summary='Equipment calibration due',
                note='%s (%s) is due for calibration.' % (equipment.name, equipment.reference),
                user_id=equipment.responsible_id.id or self.env.user.id,
            )


class IsoEquipmentCalibration(models.Model):
    _name = 'iso.equipment.calibration'
    _description = 'ISO Equipment Calibration Log'
    _order = 'date desc, id desc'

    # a calibration entry is evidence; once a newer calibration is logged the older entry
    # is history and is frozen. The latest entry stays correctable.
    _iso_locked_fields = ('equipment_id', 'date', 'performed_by', 'result', 'certificate_number',
                          'attachment', 'attachment_filename', 'notes')

    equipment_id = fields.Many2one('iso.equipment', required=True, ondelete='cascade')
    date = fields.Date(default=fields.Date.context_today, required=True)
    performed_by = fields.Char()
    result = fields.Selection([
        ('pass', 'Pass'),
        ('fail', 'Fail'),
    ], default='pass', required=True)
    certificate_number = fields.Char()
    attachment = fields.Binary(string='Certificate')
    attachment_filename = fields.Char()
    notes = fields.Text()
    is_frozen = fields.Boolean(compute='_compute_is_frozen')

    @api.depends('equipment_id.calibration_ids.date', 'date')
    def _compute_is_frozen(self):
        enabled = self.env['iso.equipment.calibration']._iso_lock_enabled()
        for calibration in self:
            calibration.is_frozen = enabled and calibration._is_superseded()

    @api.model
    def _iso_lock_enabled(self):
        return self.env['iso.ncr']._iso_lock_enabled()

    def _is_superseded(self):
        self.ensure_one()
        if not self.id or not self.equipment_id:
            return False
        key = (self.date, self.id)
        return any((other.date, other.id) > key
                   for other in self.equipment_id.calibration_ids
                   if other.id and other.date and other != self)

    def _frozen_calibrations(self):
        if not self._iso_lock_enabled():
            return self.browse()
        return self.filtered(lambda c: c._is_superseded())

    def write(self, vals):
        fnames = set(vals) & set(self._iso_locked_fields)
        if fnames:
            frozen = self._frozen_calibrations().filtered(
                lambda c: any(iso_value_changed(c, f, vals[f]) for f in fnames))
            if frozen:
                raise UserError(_(
                    'This calibration entry of %s has been superseded by a later calibration and '
                    'is kept as evidence; it can no longer be changed.',
                    ', '.join(frozen.equipment_id.mapped('display_name'))))
        return super().write(vals)

    def unlink(self):
        frozen = self._frozen_calibrations()
        if frozen:
            raise UserError(_(
                'Superseded calibration entries of %s are kept as evidence and cannot be deleted.',
                ', '.join(frozen.equipment_id.mapped('display_name'))))
        return super().unlink()
