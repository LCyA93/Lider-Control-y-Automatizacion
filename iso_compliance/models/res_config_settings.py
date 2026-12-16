# -*- coding: utf-8 -*-

from odoo import fields, models

from .iso_standard_clause import STANDARDS


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    iso_capa_effectiveness_days = fields.Integer(
        string='CAPA Effectiveness Check (days)', default=30,
        config_parameter='iso_compliance.capa_effectiveness_days')
    iso_document_review_days = fields.Integer(
        string='Document Review Cycle (days)', default=365,
        config_parameter='iso_compliance.document_review_days')
    iso_document_review_alert_days = fields.Integer(
        string='Document Review Reminder Lead Time (days)', default=15,
        config_parameter='iso_compliance.document_review_alert_days')
    iso_complaint_sla_hours = fields.Integer(
        string='Customer Complaint Response SLA (hours)', default=48,
        config_parameter='iso_compliance.complaint_sla_hours')
    iso_equipment_calibration_alert_days = fields.Integer(
        string='Equipment Calibration Reminder Lead Time (days)', default=15,
        config_parameter='iso_compliance.equipment_calibration_alert_days')
    iso_disable_record_lock = fields.Boolean(
        string='Allow Editing of Approved / Closed Records',
        config_parameter='iso_compliance.disable_record_lock',
        help='By default approved documents, closed NCRs and CAPAs, completed audits and closed '
             'management reviews are frozen, as ISO 9001 clause 7.5.3 expects. Enable this only '
             'if your process requires editing them in place.')

    iso_reopen_manager_only = fields.Boolean(
        string='Only Quality Managers Can Reopen',
        config_parameter='iso_compliance.reopen_manager_only',
        help='Restrict reopening closed NCRs, closed management reviews, obsolete documents, '
             'completed supplier evaluations, closed risks and finished objectives to Quality '
             'Managers. Closed CAPAs and completed audits always require a Quality Manager.')

    iso_esign_required = fields.Boolean(
        string='Require Electronic Signatures',
        config_parameter='iso_compliance.esign_required',
        help='Approving, verifying, closing, completing and reopening ISO records asks the user '
             'to re-enter their password and records a signature with its meaning and reason '
             '(FDA 21 CFR Part 11 style). The audit trail itself is always recorded.')

    iso_default_standard = fields.Selection(
        STANDARDS, string='Default Standard', default='iso9001_2026',
        config_parameter='iso_compliance.default_standard',
        help='Standard preselected on new audits, checklist templates and clauses. Keep '
             'ISO 9001:2015 until your certification moves to ISO 9001:2026 (2015 '
             'certificates remain valid until 30 September 2029).')

    iso_complaint_responsible_id = fields.Many2one(
        'res.users', string='Portal Complaint Owner',
        config_parameter='iso_compliance.complaint_responsible_id',
        domain="[('share', '=', False)]",
        help='Internal user responsible for complaints customers submit through the portal. '
             'Defaults to the first Quality Manager.')

    iso_document_view_only = fields.Boolean(
        string='View-Only Controlled Documents',
        help='Users read controlled documents in the in-browser viewer, with download and '
             'print disabled, and only the revision in force. Quality Managers and users with '
             'the "Download Controlled Document Files" right can still download, upload and '
             'open superseded revisions.')

    def get_values(self):
        res = super().get_values()
        file_group = self.env.ref('iso_compliance.group_iso_document_file', raise_if_not_found=False)
        user_group = self.env.ref('iso_compliance.group_iso_user', raise_if_not_found=False)
        res['iso_document_view_only'] = bool(
            file_group and user_group and file_group not in user_group.all_implied_ids)
        return res

    def _iso_set_document_view_only(self):
        file_group = self.env.ref('iso_compliance.group_iso_document_file').sudo()
        user_group = self.env.ref('iso_compliance.group_iso_user').sudo()
        # only the implication from ISO User changes: users granted the right directly,
        # and Quality Managers, keep it
        if self.iso_document_view_only:
            user_group._remove_group(file_group)
        else:
            user_group._apply_group(file_group)

    def set_values(self):
        ICP = self.env['ir.config_parameter'].sudo()
        old_days = ICP.get_param('iso_compliance.capa_effectiveness_days', '30')
        super().set_values()
        self._iso_set_document_view_only()
        if ICP.get_param('iso_compliance.capa_effectiveness_days', '30') != old_days:
            # the check date is stored; refresh it for CAPAs still waiting on verification.
            # Closed CAPAs keep the date they were actually verified against.
            capas = self.env['iso.capa'].sudo().search([
                ('state', '!=', 'closed'), ('date_implemented', '!=', False)])
            if capas:
                self.env.add_to_compute(capas._fields['effectiveness_check_date'], capas)
                capas.flush_recordset(['effectiveness_check_date'])
