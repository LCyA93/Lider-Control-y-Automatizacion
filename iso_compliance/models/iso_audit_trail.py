# -*- coding: utf-8 -*-

import hashlib
import json
import logging
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import str2bool

_logger = logging.getLogger(__name__)

# serialises appends to the hash chain across concurrent transactions
_CHAIN_LOCK_KEY = 0x1509_0001

TRAIL_EVENTS = [
    ('review', 'Review Completed'),
    ('approve', 'Approved'),
    ('revise', 'Revision Started'),
    ('obsolete', 'Made Obsolete'),
    ('verify_effective', 'Verified Effective'),
    ('verify_ineffective', 'Verified Not Effective'),
    ('complete', 'Completed'),
    ('close', 'Closed'),
    ('reopen', 'Reopened'),
    ('signature_failed', 'Failed Signature Attempt'),
]

# the meaning of a signature (21 CFR 11.50(a)(3)) for each event
SIGNATURE_MEANING = {
    'review': 'Review',
    'approve': 'Approval',
    'revise': 'Authorship',
    'obsolete': 'Approval',
    'verify_effective': 'Verification',
    'verify_ineffective': 'Verification',
    'complete': 'Responsibility',
    'close': 'Approval',
    'reopen': 'Responsibility',
    'signature_failed': '',
}

class EsignProof:
    """Proof that the e-signature dialog re-authenticated the user, passed in the context.

    Only the wizard creates it after checking the password. A context received over RPC
    is plain JSON and can never contain an instance, so a client cannot fake a signature
    by sending a context key.
    """
    __slots__ = ('reason',)

    def __init__(self, reason):
        self.reason = reason or False


def esign_proof(env):
    proof = env.context.get('iso_esign')
    return proof if isinstance(proof, EsignProof) else None


MAX_FAILED_SIGNATURES = 5
FAILED_SIGNATURE_WINDOW = timedelta(minutes=15)


class IsoAuditTrail(models.Model):
    """Append-only, hash-chained log of the quality-relevant events of ISO records.

    Every entry stores the hash of the previous entry, so editing or deleting a row
    directly in the database breaks the chain, which "Verify Integrity" reports.
    """
    _name = 'iso.audit.trail'
    _description = 'ISO Audit Trail Entry'
    _order = 'id desc'
    _rec_name = 'res_name'

    res_model = fields.Char(string='Model', required=True, readonly=True, index=True)
    res_id = fields.Integer(string='Record ID', required=True, readonly=True, index=True)
    res_name = fields.Char(string='Record', readonly=True)
    event = fields.Selection(TRAIL_EVENTS, required=True, readonly=True, index=True)
    meaning = fields.Char(string='Signature Meaning', readonly=True)
    user_id = fields.Many2one('res.users', string='User', readonly=True, ondelete='restrict')
    user_name = fields.Char(string='Signer Name', readonly=True,
                            help='Name of the user at signing time, kept even if the user is renamed.')
    user_login = fields.Char(string='Signer Login', readonly=True)
    timestamp = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)
    signed = fields.Boolean(string='E-Signed', readonly=True,
                            help='The user re-entered their password to sign this event.')
    reason = fields.Text(readonly=True)
    content_hash = fields.Char(string='Record Fingerprint', readonly=True,
                               help='SHA-256 of the record content at the time of the event.')
    previous_hash = fields.Char(readonly=True)
    entry_hash = fields.Char(readonly=True, index=True)
    company_id = fields.Many2one('res.company', readonly=True, default=lambda self: self.env.company)

    @api.model
    def _hash_payload(self, vals, previous_hash):
        payload = [
            previous_hash or '',
            vals['res_model'], int(vals['res_id']), vals.get('res_name') or '',
            vals['event'], vals.get('meaning') or '',
            int(vals.get('user_id') or 0), vals.get('user_name') or '', vals.get('user_login') or '',
            fields.Datetime.to_string(vals['timestamp']), bool(vals.get('signed')),
            vals.get('reason') or '', vals.get('content_hash') or '',
        ]
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()

    @api.model
    def _append(self, record, event, reason=None, signed=False, user=None):
        """Append one chained entry for ``record``. Returns the new entry."""
        record.ensure_one()
        user = user or self.env.user
        with_content = event != 'signature_failed'
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s)", (_CHAIN_LOCK_KEY,))
        self.env.cr.execute("SELECT entry_hash FROM iso_audit_trail ORDER BY id DESC LIMIT 1")
        row = self.env.cr.fetchone()
        previous_hash = row[0] if row else ''
        vals = {
            'res_model': record._name,
            'res_id': record.id,
            'res_name': record.display_name,
            'event': event,
            'meaning': SIGNATURE_MEANING.get(event, ''),
            'user_id': user.id,
            'user_name': user.name,
            'user_login': user.login,
            'timestamp': fields.Datetime.now(),
            'signed': bool(signed),
            'reason': reason or False,
            'content_hash': (record._iso_content_fingerprint()
                             if with_content and hasattr(record, '_iso_content_fingerprint') else False),
            'company_id': (record.company_id.id if 'company_id' in record._fields and record.company_id
                           else self.env.company.id),
        }
        vals['previous_hash'] = previous_hash
        vals['entry_hash'] = self._hash_payload(vals, previous_hash)
        return self.sudo().with_context(iso_trail_append=True).create(vals)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('iso_trail_append'):
            raise UserError(_('Audit trail entries are written by the system only.'))
        return super().create(vals_list)

    def write(self, vals):
        raise UserError(_('Audit trail entries cannot be modified.'))

    def unlink(self):
        raise UserError(_('Audit trail entries cannot be deleted.'))

    @api.model
    def _verify_chain(self):
        """Return (checked_count, first_broken_entry_or_None)."""
        self.env.cr.execute("""
            SELECT id, res_model, res_id, res_name, event, meaning, user_id, user_name, user_login,
                   timestamp, signed, reason, content_hash, previous_hash, entry_hash
              FROM iso_audit_trail ORDER BY id
        """)
        previous_hash = ''
        count = 0
        for row in self.env.cr.dictfetchall():
            count += 1
            expected = self._hash_payload(row, previous_hash)
            if row['previous_hash'] != previous_hash or row['entry_hash'] != expected:
                return count, self.browse(row['id'])
            previous_hash = row['entry_hash']
        return count, None

    def action_verify_integrity(self):
        count, broken = self._verify_chain()
        if broken:
            message = _('Integrity check FAILED at entry #%(id)s (%(record)s). The trail was altered '
                        'outside the application after that point.', id=broken.id, record=broken.res_name)
            kind = 'danger'
        else:
            message = _('Integrity verified: all %s audit trail entries are intact.', count)
            kind = 'success'
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': _('Audit Trail Integrity'), 'message': message, 'type': kind, 'sticky': bool(broken)},
        }

    def action_open_record(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'view_mode': 'form',
        }

    # ------------------------------------------------------------ failures

    @api.model
    def _recent_failures(self, user):
        since = fields.Datetime.now() - FAILED_SIGNATURE_WINDOW
        return self.sudo().search_count([
            ('event', '=', 'signature_failed'), ('user_id', '=', user.id), ('timestamp', '>=', since),
        ])

    @api.model
    def _log_failure(self, record, user):
        self._append(record, 'signature_failed', user=user)
        _logger.warning('iso_compliance: failed e-signature attempt by user %s on %s,%s',
                        user.login, record._name, record.id)


class IsoSignatureMixin(models.AbstractModel):
    """Audit trail + optional electronic signature for ISO workflow actions."""
    _name = 'iso.signature.mixin'
    _description = 'ISO Audit Trail / E-Signature Mixin'

    iso_trail_count = fields.Integer(compute='_compute_iso_trail_count', string='Audit Trail')

    def _compute_iso_trail_count(self):
        Trail = self.env['iso.audit.trail'].sudo()
        counts = dict(Trail._read_group(
            [('res_model', '=', self._name), ('res_id', 'in', self.ids)], ['res_id'], ['__count']))
        for record in self:
            record.iso_trail_count = counts.get(record.id, 0)

    def _iso_trail_entries(self):
        self.ensure_one()
        return self.env['iso.audit.trail'].sudo().search(
            [('res_model', '=', self._name), ('res_id', '=', self.id),
             ('event', '!=', 'signature_failed')], order='id')

    def action_view_audit_trail(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Audit Trail'),
            'res_model': 'iso.audit.trail',
            'view_mode': 'list,form',
            'domain': [('res_model', '=', self._name), ('res_id', '=', self.id)],
        }

    # --------------------------------------------------------- fingerprint

    def _iso_fingerprint_fields(self):
        return ['display_name', 'state'] + list(getattr(self, '_iso_locked_fields', ()))

    def _iso_fingerprint_extra(self):
        return []

    def _iso_content_fingerprint(self):
        self.ensure_one()
        data = {}
        for fname in self._iso_fingerprint_fields():
            if fname == 'display_name':
                data[fname] = self.display_name
                continue
            field = self._fields.get(fname)
            if not field or field.type == 'binary':
                continue
            value = self[fname]
            if field.type == 'many2one':
                value = value.id
            elif field.type in ('one2many', 'many2many'):
                value = sorted(value.ids)
            elif field.type in ('date', 'datetime'):
                value = str(value) if value else None
            elif field.type == 'reference':
                value = '%s,%s' % (value._name, value.id) if value else None
            data[fname] = value
        data['_extra'] = self._iso_fingerprint_extra()
        return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()

    # ---------------------------------------------------------- signature

    @api.model
    def _iso_esign_required(self):
        return str2bool(self.env['ir.config_parameter'].sudo().get_param(
            'iso_compliance.esign_required', 'False'))

    def _iso_request_signature(self, method, event, reason_required=False):
        """Return the signature dialog action if this call still needs a signature.

        Call at the top of a workflow action, after its own validations:
            action = self._iso_request_signature('action_approve', 'approve')
            if action:
                return action
        """
        if not self or not self._iso_esign_required() or esign_proof(self.env):
            return None
        return self.env['iso.esign.wizard']._action_open(self, method, event, reason_required)

    def _iso_log(self, event):
        """Log ``event`` for every record; carries the signature when one was given."""
        proof = esign_proof(self.env)
        signed = bool(proof)
        reason = proof.reason if proof else False
        Trail = self.env['iso.audit.trail']
        for record in self:
            Trail._append(record, event, reason=reason, signed=signed)
            if signed:
                record.message_post(body=_(
                    'Electronically signed by %(user)s: %(event)s (%(meaning)s).%(reason)s',
                    user=self.env.user.name,
                    event=dict(TRAIL_EVENTS)[event],
                    meaning=SIGNATURE_MEANING[event],
                    reason=(' ' + _('Reason: %s', reason)) if reason else '',
                ))
