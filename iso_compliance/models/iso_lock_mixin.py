# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import str2bool


# Server-side bypass for data migrations. Deliberately an object, not a boolean: a
# context coming from an RPC call is JSON, so a client can never forge this value.
SKIP_LOCK = object()

# Proof, passed in the context, that a state change comes from a workflow action (with its
# rights checks, e-signature and audit trail). Like SKIP_LOCK it is an object, so a client
# cannot send it over RPC.
WORKFLOW = object()


def iso_value_changed(record, fname, value):
    """Whether writing ``value`` would actually change ``fname`` on ``record``.

    Re-writing an identical value (imports, integrations re-syncing data) must not trip
    a lock, so scalar and many2one values are compared; x2many commands always count
    as a change.
    """
    record.ensure_one()
    field = record._fields[fname]
    if field.type in ('one2many', 'many2many'):
        return bool(value)
    if field.type == 'many2one':
        new_id = value.id if isinstance(value, models.BaseModel) else (value or False)
        return new_id != record[fname].id
    current = field.convert_to_cache(record[fname], record)
    new = field.convert_to_cache(value, record)
    if field.type in ('float', 'monetary'):
        return abs((current or 0.0) - (new or 0.0)) > 1e-9
    return (current or False) != (new or False)


class IsoLockMixin(models.AbstractModel):
    """Freeze the content of ISO records once they reach a final state.

    ISO 9001 clause 7.5.3 requires documented information (approved documents, closed
    NCR/CAPA, completed audits, held reviews) to be protected against unintended change.
    Workflow fields (state, responsible, deadlines, chatter) stay writable so the record
    can still be administered and reopened; only the fields listed in
    ``_iso_locked_fields`` are frozen, and only while the record is in one of
    ``_iso_locked_states``.

    Locking can be switched off company-wide (Settings > ISO Compliance) and bypassed
    by server code with ``with_context(iso_skip_lock=SKIP_LOCK)`` (used by data migrations).
    """
    _name = 'iso.lock.mixin'
    _description = 'ISO Record Lock Mixin'

    _iso_locked_states = ()
    _iso_locked_fields = ()

    iso_is_locked = fields.Boolean(compute='_compute_iso_is_locked', string='Locked')

    # the abstract mixin itself has no 'state'; the concrete models all do
    @api.depends(lambda self: ['state'] if 'state' in self._fields else [])
    def _compute_iso_is_locked(self):
        enabled = self._iso_lock_enabled()
        for record in self:
            record.iso_is_locked = enabled and record._iso_is_record_locked()

    @api.model
    def _iso_lock_enabled(self):
        if self.env.context.get('iso_skip_lock') is SKIP_LOCK:
            return False
        return not str2bool(self.env['ir.config_parameter'].sudo().get_param(
            'iso_compliance.disable_record_lock', 'False'))

    def _iso_is_record_locked(self):
        self.ensure_one()
        return self.state in self._iso_locked_states

    def _iso_check_write_lock(self, vals):
        if not self._iso_locked_states or not self._iso_lock_enabled():
            return
        fnames = set(vals) & set(self._iso_locked_fields)
        if not fnames:
            return
        for record in self:
            if not record._iso_is_record_locked():
                continue
            changed = [f for f in fnames if iso_value_changed(record, f, vals[f])]
            if changed:
                labels = ', '.join(sorted(record._fields[f].string for f in changed))
                raise UserError(_(
                    '%(record)s is locked because it is %(state)s, so these fields can no '
                    'longer be changed: %(fields)s.\n\nReopen or revise the record first; the '
                    'change will then be recorded in its history.',
                    record=record.display_name,
                    state=dict(record._fields['state']._description_selection(self.env)).get(record.state),
                    fields=labels,
                ))

    def _iso_check_unlink_lock(self):
        if not self._iso_locked_states or not self._iso_lock_enabled():
            return
        locked = self.filtered(lambda r: r._iso_is_record_locked())
        if locked:
            raise UserError(_(
                '%(records)s cannot be deleted because it is locked (approved, closed or '
                'completed). Reopen it first if it really has to be removed.',
                records=', '.join(locked.mapped('display_name')),
            ))

    def _iso_in_workflow(self):
        return self.env.context.get('iso_workflow') is WORKFLOW

    def _iso_workflow_write(self, vals):
        """Write from a workflow action: allowed to move the record into or out of a
        locked state."""
        return self.with_context(iso_workflow=WORKFLOW).write(vals)

    def _iso_state_label(self, state):
        return dict(self._fields['state']._description_selection(self.env)).get(state, state)

    def _iso_check_state_change(self, vals):
        """Entering or leaving a locked state is reserved to the workflow actions.

        Otherwise anyone with write access could close a CAPA without verification, or
        unlock a closed record without reopen rights, e-signature or audit trail, simply by
        writing its state.
        """
        if 'state' not in vals or not self._iso_locked_states or self._iso_in_workflow():
            return
        if not self._iso_lock_enabled():
            return
        new_state = vals['state']
        for record in self:
            if record.state == new_state:
                continue
            if record.state in self._iso_locked_states or new_state in self._iso_locked_states:
                raise UserError(_(
                    '%(record)s cannot be moved from %(old)s to %(new)s this way. Use the workflow '
                    'buttons, which apply the required checks and record the change in the audit '
                    'trail.',
                    record=record.display_name, old=record._iso_state_label(record.state),
                    new=record._iso_state_label(new_state)))

    @api.model_create_multi
    def create(self, vals_list):
        if self._iso_locked_states and not self._iso_in_workflow() and self._iso_lock_enabled():
            for vals in vals_list:
                if vals.get('state') in self._iso_locked_states:
                    raise UserError(_(
                        'A record cannot be created directly as %s. Create it and complete its '
                        'workflow, or allow editing of approved/closed records in Settings to '
                        'import historical records.', self._iso_state_label(vals['state'])))
        return super().create(vals_list)

    def write(self, vals):
        self._iso_check_state_change(vals)
        self._iso_check_write_lock(vals)
        return super().write(vals)

    def unlink(self):
        self._iso_check_unlink_lock()
        return super().unlink()

    def _iso_check_reopen_rights(self):
        if not self.env.user.has_group('iso_compliance.group_iso_manager'):
            raise UserError(_('Only a Quality Manager can reopen a locked record.'))

    def _iso_check_optional_reopen_rights(self):
        """Reopen actions that every user with write access could always run.

        They stay open to those users unless the company opts in to manager-only
        reopening (Settings > ISO Compliance), so existing processes keep working.
        """
        manager_only = str2bool(self.env['ir.config_parameter'].sudo().get_param(
            'iso_compliance.reopen_manager_only', 'False'))
        if manager_only and self.filtered(lambda r: r._iso_is_record_locked()):
            self._iso_check_reopen_rights()
