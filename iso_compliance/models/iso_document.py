# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .iso_lock_mixin import WORKFLOW, iso_value_changed

from .iso_reminder import schedule_reminder_once

# Users in this group can download, upload and replace controlled document files. While
# every ISO user implies it (the default), documents behave as plain downloadable files;
# "View-only controlled documents" (Settings) removes that implication so other users can
# only read the revision in force through the in-browser viewer.
DOCUMENT_FILE_GROUP = 'iso_compliance.group_iso_document_file'


class IsoDocument(models.Model):
    _name = 'iso.document'
    _description = 'ISO Controlled Document'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'iso.lock.mixin', 'iso.signature.mixin']
    _order = 'reference'

    _iso_signable_methods = ('action_complete_review', 'action_approve', 'action_obsolete',
                             'action_reset_draft')

    _iso_locked_states = ('approved', 'obsolete')
    _iso_locked_fields = ('name', 'category', 'clause_ids')

    name = fields.Char(string='Title', required=True, tracking=True)
    reference = fields.Char(default='New', copy=False, readonly=True, tracking=True)
    category = fields.Selection([
        ('sop', 'Standard Operating Procedure'),
        ('work_instruction', 'Work Instruction'),
        ('form', 'Form'),
        ('policy', 'Policy'),
        ('record', 'Quality Record'),
    ], default='sop', required=True, tracking=True)
    clause_ids = fields.Many2many('iso.standard.clause', string='Related Clauses')
    responsible_id = fields.Many2one('res.users', string='Owner',
                                      default=lambda self: self.env.user, tracking=True)
    reviewer_id = fields.Many2one('res.users', string='Reviewer', tracking=True)
    approver_id = fields.Many2one('res.users', string='Approver', tracking=True)
    review_notes = fields.Text(string='Reviewer Notes')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('review', 'In Review'),
        ('pending_approval', 'Pending Approval'),
        ('approved', 'Approved'),
        ('obsolete', 'Obsolete'),
    ], default='draft', required=True, tracking=True)
    review_date = fields.Date(string='Next Review Date', tracking=True)

    version_ids = fields.One2many('iso.document.version', 'document_id', string='Versions')
    current_version_id = fields.Many2one('iso.document.version', string='Current Version',
                                          compute='_compute_current_version', store=True)
    current_version_number = fields.Char(related='current_version_id.version_number', string='Version')
    # the revision in force: stays the previously approved version while a new
    # revision is being drafted/reviewed, and is empty for never-approved or obsolete docs
    effective_version_id = fields.Many2one('iso.document.version', string='Effective Version',
                                           compute='_compute_effective_version', store=True)
    effective_version_number = fields.Char(related='effective_version_id.version_number',
                                           string='Effective Version No.')

    ack_ids = fields.One2many('iso.document.acknowledgment', 'document_id', string='Acknowledgments')
    ack_count = fields.Integer(compute='_compute_ack_count')
    is_acknowledged_by_me = fields.Boolean(compute='_compute_is_acknowledged_by_me')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('version_ids.version_number')
    def _compute_current_version(self):
        for doc in self:
            doc.current_version_id = doc.version_ids.sorted('id', reverse=True)[:1] if doc.version_ids else False

    @api.depends('version_ids.state')
    def _compute_effective_version(self):
        for doc in self:
            doc.effective_version_id = doc.version_ids.filtered(
                lambda v: v.state == 'effective').sorted('id', reverse=True)[:1]

    @api.depends('ack_ids')
    def _compute_ack_count(self):
        for doc in self:
            doc.ack_count = len(doc.ack_ids)

    @api.depends('ack_ids.user_id', 'ack_ids.version_id', 'current_version_id', 'effective_version_id')
    def _compute_is_acknowledged_by_me(self):
        for doc in self:
            version = doc._get_acknowledgeable_version()
            doc.is_acknowledged_by_me = bool(doc.ack_ids.filtered(
                lambda a: a.user_id == self.env.user and a.version_id == version
            ))

    def _get_acknowledgeable_version(self):
        """Users read and acknowledge the revision in force, not a draft under revision.

        A document that has never been approved has no effective version; its only
        (draft) version is used so acknowledgments keep working as they did before
        version states existed.
        """
        self.ensure_one()
        return self.effective_version_id or self.current_version_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('reference', 'New') == 'New':
                vals['reference'] = self.env['ir.sequence'].next_by_code('iso.document') or 'New'
        records = super().create(vals_list)
        for doc in records:
            if not doc.version_ids:
                self.env['iso.document.version'].create({
                    'document_id': doc.id,
                    'version_number': '1.0',
                    'author_id': doc.responsible_id.id or self.env.user.id,
                })
        return records

    def unlink(self):
        # a draft that is revising an approved document still carries the revision in force
        if self._iso_lock_enabled():
            in_force = self.filtered('effective_version_id')
            if in_force:
                raise UserError(_(
                    '%s has an effective (approved) version and cannot be deleted. Mark it '
                    'obsolete instead.', ', '.join(in_force.mapped('display_name'))))
        return super().unlink()

    def _iso_fingerprint_extra(self):
        # the signed content of a document is its versions and their files
        attachments = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'iso.document.version'), ('res_field', '=', 'attachment'),
            ('res_id', 'in', self.version_ids.ids)])
        checksums = {a.res_id: a.checksum for a in attachments}
        return [(v.id, v.version_number, v.state, v.change_notes or '', checksums.get(v.id, ''))
                for v in self.version_ids.sorted('id')]

    def action_submit_review(self):
        for doc in self:
            if not doc.reviewer_id:
                raise UserError(_('Assign a reviewer before submitting this document for review.'))
        self.write({'state': 'review'})

    def action_complete_review(self):
        signature = self._iso_request_signature('action_complete_review', 'review')
        if signature:
            return signature
        self.write({'state': 'pending_approval'})
        self._iso_log('review')

    def _check_can_approve(self):
        if self.env.user.has_group('iso_compliance.group_iso_manager'):
            return
        for doc in self:
            if doc.approver_id and doc.approver_id != self.env.user:
                raise UserError(_('Only the assigned approver or a Quality Manager can approve this document.'))
            if not doc.approver_id:
                raise UserError(_('Only a Quality Manager can approve a document with no assigned approver.'))

    def action_approve(self):
        self._check_can_approve()
        signature = self._iso_request_signature('action_approve', 'approve')
        if signature:
            return signature
        days = int(self.env['ir.config_parameter'].sudo().get_param(
            'iso_compliance.document_review_days', default='365'))
        for doc in self:
            doc._iso_workflow_write({
                'state': 'approved',
                'approver_id': doc.approver_id.id or self.env.user.id,
                'review_date': fields.Date.context_today(self) + timedelta(days=days),
            })
            new_version = doc.current_version_id
            (doc.version_ids - new_version).filtered(lambda v: v.state == 'effective')._iso_set_state(
                'superseded')
            if new_version:
                new_version._iso_set_state('effective')
        self._iso_log('approve')
        self._iso_on_approved()

    def _iso_on_approved(self):
        """Hook run after documents are approved (a new version is in force)."""

    def action_obsolete(self):
        signature = self._iso_request_signature('action_obsolete', 'obsolete')
        if signature:
            return signature
        self.version_ids.filtered(lambda v: v.state == 'effective')._iso_set_state('superseded')
        self._iso_workflow_write({'state': 'obsolete'})
        self._iso_log('obsolete')

    def action_reset_draft(self):
        self._iso_check_optional_reopen_rights()
        obsolete = self.filtered(lambda d: d.state == 'obsolete')
        if obsolete:
            signature = self._iso_request_signature('action_reset_draft', 'reopen', reason_required=True)
            if signature:
                return signature
        self._iso_workflow_write({'state': 'draft'})
        obsolete._iso_log('reopen')

    def action_new_version(self):
        self.ensure_one()
        if self.state != 'approved':
            raise UserError(_('Only an approved document can be revised into a new version.'))
        last = self.version_ids.sorted('id', reverse=True)[:1] if self.version_ids else False
        # the author may not be allowed to download files (view-only mode): the file is
        # copied server-side without being exposed to them
        last_file = last.sudo() if last else False
        try:
            next_number = '%.1f' % (float(last.version_number) + 1.0) if last else '1.0'
        except ValueError:
            next_number = 'New'
        # the approved revision stays effective (and acknowledgeable) until this new
        # draft is approved; carry its file forward so the author edits from the current text
        self.env['iso.document.version'].create({
            'document_id': self.id,
            'version_number': next_number,
            'author_id': self.env.user.id,
        }).sudo().write({
            'attachment': last_file.attachment if last_file else False,
            'attachment_filename': last_file.attachment_filename if last_file else False,
        })
        self._iso_workflow_write({'state': 'draft'})
        self._iso_log('revise')

    def action_view_document(self):
        """Open the revision in force in the in-browser viewer."""
        self.ensure_one()
        if not self.effective_version_id:
            raise UserError(_('%s has no approved revision in force to view.', self.display_name))
        return self.effective_version_id.action_view_file()

    def action_acknowledge(self):
        self.ensure_one()
        if not self.is_acknowledged_by_me:
            self.env['iso.document.acknowledgment'].create({
                'document_id': self.id,
                'version_id': self._get_acknowledgeable_version().id,
                'user_id': self.env.user.id,
            })

    @api.model
    def _cron_check_review_due(self):
        today = fields.Date.context_today(self)
        alert_days = int(self.env['ir.config_parameter'].sudo().get_param(
            'iso_compliance.document_review_alert_days', default='15'))
        alert_date = today + timedelta(days=alert_days)
        due_docs = self.search([
            ('state', '=', 'approved'),
            ('review_date', '<=', fields.Date.to_string(alert_date)),
        ])
        template = self.env.ref('iso_compliance.mail_template_document_review_due', raise_if_not_found=False)
        for doc in due_docs:
            scheduled = schedule_reminder_once(
                doc, 'iso_compliance.mail_activity_type_document_review',
                legacy_summary='Review controlled document',
                summary=_('Review controlled document'),
                note=_('%s is due for periodic review on %s.') % (doc.reference, doc.review_date),
                user_id=doc.responsible_id.id or self.env.user.id,
            )
            if not scheduled:
                continue
            if template and doc.responsible_id.email:
                template.send_mail(doc.id, force_send=False)

    def action_view_acknowledgments(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Training Acknowledgments'),
            'res_model': 'iso.document.acknowledgment',
            'view_mode': 'list',
            'views': [(self.env.ref('iso_compliance.view_iso_document_acknowledgment_list').id, 'list')],
            'domain': [('document_id', '=', self.id)],
        }


class IsoDocumentVersion(models.Model):
    _name = 'iso.document.version'
    _description = 'ISO Document Version'
    _order = 'id desc'
    _rec_name = 'version_number'

    _iso_locked_fields = ('version_number', 'date', 'author_id', 'change_notes',
                          'attachment', 'attachment_filename')

    document_id = fields.Many2one('iso.document', required=True, ondelete='cascade')
    version_number = fields.Char(required=True, default='1.0')
    date = fields.Date(default=fields.Date.context_today)
    author_id = fields.Many2one('res.users', default=lambda self: self.env.user)
    change_notes = fields.Text()
    attachment = fields.Binary(string='File', groups=DOCUMENT_FILE_GROUP)
    attachment_filename = fields.Char(string='Filename')
    has_file = fields.Boolean(compute='_compute_file_info')
    file_mimetype = fields.Char(compute='_compute_file_info')
    can_view_file = fields.Boolean(compute='_compute_can_view_file',
                                   help='The current user may open this revision in the document viewer.')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('effective', 'Effective'),
        ('superseded', 'Superseded'),
    ], default='draft', required=True, readonly=True, copy=False,
        help='Effective: the approved revision in force. Superseded: replaced by a later '
             'approved revision (or the document was made obsolete). Approved and superseded '
             'revisions are frozen.')

    is_frozen = fields.Boolean(compute='_compute_is_frozen')

    @api.depends('state')
    def _compute_is_frozen(self):
        enabled = self.env['iso.document']._iso_lock_enabled()
        for version in self:
            version.is_frozen = enabled and version.state in ('effective', 'superseded')

    def _compute_file_info(self):
        # read the attachment metadata only: never the file content, which the current
        # user may not be allowed to access
        attachments = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', self._name), ('res_field', '=', 'attachment'),
            ('res_id', 'in', self.ids)]) if self.ids else self.env['ir.attachment']
        mimetypes = {a.res_id: a.mimetype for a in attachments}
        for version in self:
            mimetype = mimetypes.get(version.id) if version.id else False
            version.has_file = bool(mimetype)
            version.file_mimetype = mimetype or False

    @api.depends_context('uid')
    @api.depends('state', 'has_file', 'document_id.effective_version_id')
    def _compute_can_view_file(self):
        for version in self:
            version.can_view_file = version.has_file and version._iso_can_view_file()

    @api.model
    def _iso_can_download_files(self):
        return self.env.su or self.env.user.has_group(DOCUMENT_FILE_GROUP)

    def _iso_can_view_file(self):
        """Whether the current user may read this revision in the viewer.

        Users with the file right see every revision. Others see the revision in force;
        a draft revision only when they own, review, approve or wrote it; superseded
        revisions never, so nobody works from an out-of-date copy.
        """
        self.ensure_one()
        if self._iso_can_download_files():
            return True
        document = self.document_id
        if self.state == 'effective':
            return self == document.effective_version_id
        if self.state == 'draft':
            involved = document.responsible_id | document.reviewer_id | document.approver_id | self.author_id
            return self.env.user in involved
        return False

    def action_view_file(self):
        self.ensure_one()
        if not self.has_file:
            raise UserError(_('Version %s has no file to view.', self.version_number))
        if not self._iso_can_view_file():
            raise UserError(_(
                'You are not allowed to view version %s of %s. Only the revision in force can '
                'be viewed; ask a Quality Manager if you need an older or draft revision.',
                self.version_number, self.document_id.display_name))
        return {
            'type': 'ir.actions.act_url',
            'url': '/iso_compliance/document/version/%s/view' % self.id,
            'target': 'new',
        }

    @api.model
    def _iso_default_file_access(self):
        """Every ISO user may download document files unless view-only mode is enabled."""
        self.env.ref('iso_compliance.group_iso_user').sudo()._apply_group(
            self.env.ref(DOCUMENT_FILE_GROUP).sudo())

    def _iso_locked_versions(self):
        if not self.env['iso.document']._iso_lock_enabled():
            return self.browse()
        return self.filtered(lambda v: v.state in ('effective', 'superseded'))

    def _iso_set_state(self, state):
        """Change the version state from the document workflow (approval, obsolescence)."""
        return self.with_context(iso_workflow=WORKFLOW).write({'state': state})

    def _iso_state_change_allowed(self):
        # the state of a version decides which revision is in force: only approving or
        # obsoleting the document may change it
        return (self.env.context.get('iso_workflow') is WORKFLOW
                or not self.env['iso.document']._iso_lock_enabled())

    def _iso_raise_state_change(self):
        raise UserError(_(
            'A version becomes effective or superseded only by approving or obsoleting its '
            'document.'))

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get('state', 'draft') != 'draft' for vals in vals_list) \
                and not self._iso_state_change_allowed():
            self._iso_raise_state_change()
        return super().create(vals_list)

    def write(self, vals):
        if 'state' in vals and any(v.state != vals['state'] for v in self) \
                and not self._iso_state_change_allowed():
            self._iso_raise_state_change()
        fnames = set(vals) & set(self._iso_locked_fields)
        if fnames:
            changed = self._iso_locked_versions().filtered(
                lambda v: any(iso_value_changed(v, f, vals[f]) for f in fnames))
            if changed:
                raise UserError(_(
                    'Version %s has been approved and is frozen. Create a new revision instead.',
                    ', '.join(changed.mapped('version_number')),
                ))
        return super().write(vals)

    def unlink(self):
        locked = self._iso_locked_versions()
        if locked:
            raise UserError(_(
                'Version %s has been approved and cannot be deleted; it is part of the '
                'document history.', ', '.join(locked.mapped('version_number'))))
        return super().unlink()


class IsoDocumentAcknowledgment(models.Model):
    _name = 'iso.document.acknowledgment'
    _description = 'ISO Document Training Acknowledgment'
    _order = 'date desc'

    document_id = fields.Many2one('iso.document', required=True, ondelete='cascade')
    version_id = fields.Many2one('iso.document.version', required=True, ondelete='cascade')
    user_id = fields.Many2one('res.users', required=True, default=lambda self: self.env.user)
    date = fields.Datetime(default=fields.Datetime.now)

    _doc_version_user_uniq = models.Constraint(
        'unique(document_id, version_id, user_id)',
        'This user has already acknowledged this document version.',
    )
