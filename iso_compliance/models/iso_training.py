# -*- coding: utf-8 -*-

from odoo import api, fields, models, tools, _

TRAINING_ACTIVITY = 'iso_compliance.mail_activity_type_read_acknowledge'


def _iso_reader_domain(self):
    # a required reader must be able to open and acknowledge the document
    group = self.env.ref('iso_compliance.group_iso_user', raise_if_not_found=False)
    return [('share', '=', False)] + ([('all_group_ids', 'in', group.ids)] if group else [])


class IsoTrainingAudience(models.Model):
    """A reusable group of people who must read a set of controlled documents
    (e.g. "Warehouse operators", "Line supervisors")."""
    _name = 'iso.training.audience'
    _description = 'ISO Training Audience'
    _order = 'name'

    name = fields.Char(required=True)
    description = fields.Text()
    user_ids = fields.Many2many('res.users', 'iso_training_audience_user_rel', 'audience_id', 'user_id',
                                string='Members', domain=_iso_reader_domain,
                                help='Only users with access to ISO Compliance can be required readers.')
    member_count = fields.Integer(compute='_compute_member_count')
    document_ids = fields.Many2many('iso.document', 'iso_document_audience_rel', 'audience_id', 'document_id',
                                    string='Required Documents')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.depends('user_ids')
    def _compute_member_count(self):
        for audience in self:
            audience.member_count = len(audience.user_ids)

    def write(self, vals):
        res = super().write(vals)
        if 'user_ids' in vals or 'document_ids' in vals:
            # new members / documents: ask the newly required readers to acknowledge
            self.document_ids._iso_schedule_training()
        return res


class IsoDocumentTraining(models.Model):
    _inherit = 'iso.document'

    audience_ids = fields.Many2many('iso.training.audience', 'iso_document_audience_rel', 'document_id',
                                    'audience_id', string='Training Audiences',
                                    help='Groups of people who must read and acknowledge this document.')
    required_user_ids = fields.Many2many('res.users', 'iso_document_required_user_rel', 'document_id',
                                         'user_id', string='Additional Required Readers',
                                         domain=_iso_reader_domain)
    training_reader_ids = fields.Many2many('res.users', compute='_compute_training', string='Required Readers')
    training_pending_ids = fields.Many2many('res.users', compute='_compute_training', string='Not Yet Acknowledged')
    training_required_count = fields.Integer(compute='_compute_training', string='Required')
    training_done_count = fields.Integer(compute='_compute_training', string='Acknowledged')
    training_rate = fields.Float(compute='_compute_training', string='Training Completion (%)')
    is_training_pending_for_me = fields.Boolean(compute='_compute_training',
                                                search='_search_is_training_pending_for_me')

    def _get_training_readers(self):
        self.ensure_one()
        users = self.required_user_ids | self.audience_ids.filtered('active').user_ids
        if not users:
            return users
        return users.search([('id', 'in', users.ids), ('active', '=', True)] + _iso_reader_domain(self))

    @api.depends('audience_ids.user_ids', 'audience_ids.active', 'required_user_ids',
                 'ack_ids.user_id', 'ack_ids.version_id', 'effective_version_id')
    def _compute_training(self):
        for doc in self:
            readers = doc._get_training_readers()
            version = doc.effective_version_id
            done = doc.ack_ids.filtered(lambda a: a.version_id == version).user_id & readers if version else readers.browse()
            pending = (readers - done) if version else readers.browse()
            doc.training_reader_ids = readers
            doc.training_pending_ids = pending
            doc.training_required_count = len(readers) if version else 0
            doc.training_done_count = len(done)
            doc.training_rate = (len(done) / len(readers) * 100) if version and readers else 0.0
            doc.is_training_pending_for_me = self.env.user in pending

    def _search_is_training_pending_for_me(self, operator, value):
        # Odoo 19 normalises '= True' to "in {True}"; negations are derived from it
        if operator != 'in':
            return NotImplemented
        uid = self.env.uid
        candidates = self.search([
            ('effective_version_id', '!=', False),
            '|', ('required_user_ids', 'in', uid), ('audience_ids.user_ids', 'in', uid),
        ])
        pending = candidates.filtered(lambda d: self.env.user in d.training_pending_ids)
        if True in value and False not in value:
            return [('id', 'in', pending.ids)]
        if False in value and True not in value:
            return [('id', 'not in', pending.ids)]
        return []

    # ------------------------------------------------------------ reminders

    def _iso_schedule_training(self):
        """Give every required reader who has not acknowledged the version in force a
        "Read & Acknowledge" activity (once per reader and document)."""
        activity_type = self.env.ref(TRAINING_ACTIVITY, raise_if_not_found=False)
        if not activity_type:
            return
        Activity = self.env['mail.activity'].sudo()
        for doc in self.filtered('effective_version_id'):
            pending = doc.training_pending_ids
            if not pending:
                continue
            summary = _('Read and acknowledge %(ref)s v%(version)s',
                        ref=doc.reference, version=doc.effective_version_number)
            open_activities = Activity.search([
                ('res_model', '=', 'iso.document'), ('res_id', '=', doc.id),
                ('activity_type_id', '=', activity_type.id), ('user_id', 'in', pending.ids),
            ])
            # a reminder still open from the previous version now asks for the new one
            open_activities.filtered(lambda a: a.summary != summary).write({'summary': summary})
            existing = set(open_activities.mapped('user_id').ids)
            for user in pending.filtered(lambda u: u.id not in existing):
                doc.sudo().activity_schedule(TRAINING_ACTIVITY, summary=summary, user_id=user.id)

    def _iso_clear_training_activities(self, users=None):
        activity_type = self.env.ref(TRAINING_ACTIVITY, raise_if_not_found=False)
        if not activity_type or not self:
            return
        domain = [('res_model', '=', 'iso.document'), ('res_id', 'in', self.ids),
                  ('activity_type_id', '=', activity_type.id)]
        if users is not None:
            domain.append(('user_id', 'in', users.ids))
        # removed silently: the acknowledgment record is the evidence, and a document read by
        # hundreds of people must not get hundreds of "activity done" chatter messages
        self.env['mail.activity'].sudo().search(domain).unlink()

    def _iso_on_approved(self):
        super()._iso_on_approved()
        self._iso_schedule_training()

    def action_acknowledge(self):
        res = super().action_acknowledge()
        self._iso_clear_training_activities(users=self.env.user)
        return res

    def action_obsolete(self):
        res = super().action_obsolete()
        self.filtered(lambda d: d.state == 'obsolete')._iso_clear_training_activities()
        return res

    def write(self, vals):
        res = super().write(vals)
        if 'audience_ids' in vals or 'required_user_ids' in vals:
            self._iso_schedule_training()
        return res

    @api.model
    def _cron_training_reminders(self):
        self.search([('effective_version_id', '!=', False), '|',
                     ('audience_ids', '!=', False), ('required_user_ids', '!=', False)])._iso_schedule_training()

    def action_view_training_status(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Training Status: %s', self.display_name),
            'res_model': 'iso.training.status',
            'view_mode': 'list,pivot',
            'domain': [('document_id', '=', self.id)],
        }


class IsoTrainingStatus(models.Model):
    """One row per (document in force, required reader): the training matrix."""
    _name = 'iso.training.status'
    _description = 'ISO Training Matrix'
    _auto = False
    _order = 'document_id, user_id'

    document_id = fields.Many2one('iso.document', readonly=True)
    category = fields.Selection(related='document_id.category', readonly=True)
    version_id = fields.Many2one('iso.document.version', string='Version in Force', readonly=True)
    user_id = fields.Many2one('res.users', string='Reader', readonly=True)
    state = fields.Selection([('done', 'Acknowledged'), ('pending', 'Pending')], readonly=True)
    ack_date = fields.Datetime(string='Acknowledged On', readonly=True)
    done_count = fields.Integer(string='# Acknowledged', readonly=True, aggregator='sum')
    pending_count = fields.Integer(string='# Pending', readonly=True, aggregator='sum')
    company_id = fields.Many2one('res.company', readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW %s AS (
                WITH RECURSIVE iso_groups(gid) AS (
                    -- ISO User and every group implying it (Auditor, Quality Manager, ...)
                    SELECT res_id FROM ir_model_data
                     WHERE module = 'iso_compliance' AND name = 'group_iso_user' AND model = 'res.groups'
                    UNION
                    SELECT r.gid FROM res_groups_implied_rel r JOIN iso_groups g ON r.hid = g.gid
                ),
                required AS (
                    SELECT r.document_id, r.user_id
                      FROM iso_document_required_user_rel r
                    UNION
                    SELECT da.document_id, au.user_id
                      FROM iso_document_audience_rel da
                      JOIN iso_training_audience a ON a.id = da.audience_id AND a.active
                      JOIN iso_training_audience_user_rel au ON au.audience_id = a.id
                )
                SELECT row_number() OVER (ORDER BY req.document_id, req.user_id) AS id,
                       req.document_id,
                       d.effective_version_id AS version_id,
                       req.user_id,
                       d.company_id,
                       CASE WHEN k.id IS NULL THEN 'pending' ELSE 'done' END AS state,
                       k.date AS ack_date,
                       CASE WHEN k.id IS NULL THEN 0 ELSE 1 END AS done_count,
                       CASE WHEN k.id IS NULL THEN 1 ELSE 0 END AS pending_count
                  FROM required req
                  JOIN iso_document d ON d.id = req.document_id AND d.effective_version_id IS NOT NULL
                  JOIN res_users u ON u.id = req.user_id AND u.active AND NOT u.share
                   AND EXISTS (SELECT 1 FROM res_groups_users_rel gu
                                WHERE gu.uid = u.id AND gu.gid IN (SELECT gid FROM iso_groups))
                  LEFT JOIN iso_document_acknowledgment k
                         ON k.document_id = req.document_id
                        AND k.version_id = d.effective_version_id
                        AND k.user_id = req.user_id
            )
        """ % self._table)
