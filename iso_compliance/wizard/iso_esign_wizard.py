# -*- coding: utf-8 -*-

import json

from odoo import api, fields, models, _
from odoo.exceptions import AccessDenied, UserError

from ..models.iso_audit_trail import (
    FAILED_SIGNATURE_WINDOW, MAX_FAILED_SIGNATURES, SIGNATURE_MEANING, TRAIL_EVENTS, EsignProof,
)


class IsoEsignWizard(models.TransientModel):
    """Re-authenticate the user (password) and capture the reason before a signed action."""
    _name = 'iso.esign.wizard'
    _description = 'ISO Electronic Signature'

    res_model = fields.Char(required=True, readonly=True)
    res_ids = fields.Char(required=True, readonly=True)
    method = fields.Char(required=True, readonly=True)
    event = fields.Selection(TRAIL_EVENTS, required=True, readonly=True)
    meaning = fields.Char(readonly=True)
    record_names = fields.Text(readonly=True)
    signer_name = fields.Char(readonly=True, default=lambda self: self.env.user.name)
    signer_login = fields.Char(readonly=True, default=lambda self: self.env.user.login)
    reason_required = fields.Boolean(readonly=True)
    reason = fields.Text()
    error_message = fields.Char(readonly=True)
    # never stored, not even in this transient table: the button passes it in its context,
    # exactly like Odoo's own res.users.identitycheck
    password = fields.Char(store=False)

    @api.model
    def _action_open(self, records, method, event, reason_required=False):
        wizard = self.create({
            'res_model': records._name,
            'res_ids': json.dumps(records.ids),
            'method': method,
            'event': event,
            'meaning': SIGNATURE_MEANING[event],
            'record_names': '\n'.join(records.mapped('display_name')),
            'reason_required': reason_required,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Electronic Signature: %s', dict(TRAIL_EVENTS)[event]),
            'res_model': self._name,
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'new',
        }

    @api.model
    def _check_signable(self, res_model, method):
        # the model and method come from a record the client could have written, so only
        # the declared workflow actions of ISO models can ever be run from here
        Model = self.env.get(res_model)
        if Model is None or method not in getattr(Model, '_iso_signable_methods', ()):
            raise UserError(_('This action cannot be electronically signed.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_signable(vals.get('res_model'), vals.get('method'))
        return super().create(vals_list)

    def _records(self):
        self.ensure_one()
        self._check_signable(self.res_model, self.method)
        return self.env[self.res_model].browse(json.loads(self.res_ids)).exists()

    def action_sign(self):
        self.ensure_one()
        records = self._records()
        if not records:
            raise UserError(_('The records to sign no longer exist.'))
        Trail = self.env['iso.audit.trail']
        user = self.env.user
        if Trail._recent_failures(user) >= MAX_FAILED_SIGNATURES:
            raise UserError(_(
                'Electronic signing is blocked for %(minutes)s minutes after %(count)s failed '
                'attempts. The attempts have been recorded in the audit trail.',
                minutes=int(FAILED_SIGNATURE_WINDOW.total_seconds() // 60), count=MAX_FAILED_SIGNATURES))
        if self.reason_required and not (self.reason or '').strip():
            raise UserError(_('Please give the reason for this action.'))
        password = self.env.context.get('password')
        if not password:
            raise UserError(_('Enter your password to sign.'))
        try:
            user._check_credentials(
                {'login': user.login, 'password': password, 'type': 'password'}, {'interactive': True})
        except AccessDenied:
            # recorded in this (committed) transaction; the dialog reopens with the error
            Trail._log_failure(records[:1], user)
            remaining = MAX_FAILED_SIGNATURES - Trail._recent_failures(user)
            self.error_message = _(
                'Incorrect password. The signature was not applied and the failed attempt has been '
                'recorded (%s attempt(s) left before signing is blocked).', max(remaining, 0))
            return {
                'type': 'ir.actions.act_window',
                'name': _('Electronic Signature: %s', dict(TRAIL_EVENTS)[self.event]),
                'res_model': self._name,
                'res_id': self.id,
                'view_mode': 'form',
                'target': 'new',
            }
        result = getattr(records.with_context(iso_esign=EsignProof((self.reason or '').strip())), self.method)()
        if isinstance(result, dict):
            return result
        return {'type': 'ir.actions.act_window_close'}
