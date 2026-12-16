# -*- coding: utf-8 -*-

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

# Shared by clauses, audits and checklist templates. 'iso9001' is the 2015 edition (its key
# predates the 2026 edition); both editions live side by side during the transition.
STANDARDS = [
    ('iso9001', 'ISO 9001:2015 - Quality Management'),
    ('iso9001_2026', 'ISO 9001:2026 - Quality Management'),
    ('iso14001', 'ISO 14001 - Environmental Management'),
    ('iso45001', 'ISO 45001 - Occupational Health & Safety'),
    ('other', 'Other'),
]
STANDARD_SHORT_LABELS = {
    'iso9001': '9001:2015',
    'iso9001_2026': '9001:2026',
    'iso14001': '14001',
    'iso45001': '45001',
}


def default_standard(env):
    """Standard preselected on new clauses, audits and templates (Settings > ISO Compliance)."""
    value = env['ir.config_parameter'].sudo().get_param('iso_compliance.default_standard', 'iso9001_2026')
    return value if value in dict(STANDARDS) else 'iso9001_2026'


READINESS = [
    ('ready', 'Ready'),
    ('partial', 'Partial'),
    ('gap', 'Gap'),
    ('excluded', 'Not Applicable'),
]


class IsoStandardClause(models.Model):
    _name = 'iso.standard.clause'
    _description = 'ISO Standard Clause'
    _order = 'standard, sort_key, code'

    name = fields.Char(compute='_compute_name', store=True)
    code = fields.Char(string='Clause', required=True)
    title = fields.Char(required=True)
    description = fields.Text()
    standard = fields.Selection(STANDARDS, default=lambda self: default_standard(self.env), required=True)
    # transition between editions: the clause(s) of the previous edition this clause replaces
    predecessor_ids = fields.Many2many(
        'iso.standard.clause', 'iso_standard_clause_predecessor_rel', 'clause_id', 'predecessor_id',
        string='Replaces (Previous Edition)',
        help='Equivalent clauses of the previous edition of the standard. Documents, risks, '
             'objectives and open NCRs linked to them count as evidence for this clause, so '
             'existing records need no re-linking. Audits do not carry over: the clause has to '
             'be audited against the new edition.')
    active = fields.Boolean(default=True)
    # natural order of clause numbers (4.1 < 6.1.2 < 10.2), which a text sort gets wrong
    sort_key = fields.Char(compute='_compute_sort_key', store=True, index=True)
    standard_in_use = fields.Boolean(compute='_compute_standard_in_use', search='_search_standard_in_use',
                                     string='Standard In Use',
                                     help='The standard has at least one linked document, audit, NCR, risk or objective.')

    # ISO 9001 clause 4.3: a requirement may only be excluded with a justification
    applicable = fields.Boolean(default=True,
                                help='Untick for a requirement that does not apply to your scope '
                                     '(e.g. 8.3 Design for a company without design activities).')
    exclusion_justification = fields.Text(
        help='Why this requirement does not apply to the scope of the management system.')

    # certification readiness: live evidence per clause (non-stored, computed in batch)
    readiness = fields.Selection(READINESS, compute='_compute_readiness', search='_search_readiness')
    readiness_notes = fields.Char(compute='_compute_readiness', string='Gaps')
    doc_count = fields.Integer(compute='_compute_readiness', string='Effective Documents')
    last_audit_date = fields.Date(compute='_compute_readiness', string='Last Audited')
    audit_finding_count = fields.Integer(compute='_compute_readiness', string='NC Findings (window)')
    open_ncr_count = fields.Integer(compute='_compute_readiness', string='Open NCRs')
    open_major_ncr_count = fields.Integer(compute='_compute_readiness', string='Open Major/Critical NCRs')
    risk_count = fields.Integer(compute='_compute_readiness', string='Open Risks')
    objective_count = fields.Integer(compute='_compute_readiness', string='Objectives')

    _code_standard_uniq = models.Constraint(
        'unique(code, standard)',
        'A clause with this code already exists for this standard.',
    )

    @api.depends('code', 'title')
    def _compute_name(self):
        for clause in self:
            clause.name = '%s - %s' % (clause.code, clause.title)

    @api.constrains('applicable', 'exclusion_justification')
    def _check_exclusion_justification(self):
        # ISO 9001 clause 4.3: a requirement determined as not applicable must be justified
        for clause in self:
            if not clause.applicable and not (clause.exclusion_justification or '').strip():
                raise ValidationError(_(
                    'Clause %s is excluded from scope: give the justification (ISO 9001 clause 4.3).',
                    clause.display_name))

    @api.depends('code', 'title', 'standard')
    def _compute_display_name(self):
        # two editions of ISO 9001 share clause numbers: show which one a clause belongs to
        for clause in self:
            label = STANDARD_SHORT_LABELS.get(clause.standard)
            clause.display_name = '%s (%s)' % (clause.name, label) if label else clause.name

    @api.depends('code')
    def _compute_sort_key(self):
        for clause in self:
            parts = (clause.code or '').replace(' ', '').split('.')
            clause.sort_key = '.'.join(p.zfill(4) if p.isdigit() else p for p in parts)

    @api.model
    def _standards_in_use(self):
        clause_ids = set()
        clause_ids.update(self.env['iso.document'].search([]).clause_ids.ids)
        for model in ('iso.audit.line', 'iso.ncr', 'iso.risk', 'iso.objective'):
            clause_ids.update(g[0].id for g in self.env[model]._read_group(
                [('clause_id', '!=', False)], ['clause_id']))
        return set(self.browse(clause_ids).mapped('standard'))

    def _compute_standard_in_use(self):
        in_use = self._standards_in_use()
        for clause in self:
            clause.standard_in_use = clause.standard in in_use

    def _search_standard_in_use(self, operator, value):
        if operator != 'in':
            return NotImplemented
        in_use = list(self._standards_in_use())
        if True in value and False not in value:
            return [('standard', 'in', in_use)]
        if False in value and True not in value:
            return [('standard', 'not in', in_use)]
        return []

    @api.model
    def _readiness_audit_months(self):
        return int(self.env['ir.config_parameter'].sudo().get_param(
            'iso_compliance.readiness_audit_months', default='12'))

    def _evidence_sources(self):
        """{source clause id: target clause ids} - each clause collects the evidence linked
        to itself and to the clauses of the previous edition it replaces."""
        sources = {}
        for clause in self:
            for source in clause | clause.predecessor_ids:
                sources.setdefault(source.id, set()).add(clause.id)
        return sources

    def _readiness_evidence(self):
        """Evidence per clause id, gathered in a handful of queries for the whole batch."""
        ids = self.ids
        window_start = fields.Date.context_today(self) - relativedelta(months=self._readiness_audit_months())
        evidence = {cid: {
            'docs': 0, 'last_audit': False, 'findings': 0, 'open_ncr': 0, 'open_major': 0,
            'risks': 0, 'objectives': 0,
        } for cid in ids}
        if not ids:
            return evidence, window_start
        sources = self._evidence_sources()
        source_ids = list(sources)

        docs = self.env['iso.document'].search([
            ('effective_version_id', '!=', False), ('clause_ids', 'in', source_ids)])
        for doc in docs:
            # a document linked to both editions of a clause counts once
            targets = set().union(*(sources.get(c.id, ()) for c in doc.clause_ids))
            for target in targets:
                evidence[target]['docs'] += 1

        # audits are not carried over: a clause is audited against its own edition
        lines = self.env['iso.audit.line'].search([
            ('clause_id', 'in', ids), ('audit_id.state', '=', 'done')])
        for line in lines:
            ev = evidence[line.clause_id.id]
            audit_date = (line.audit_id.date_end and line.audit_id.date_end.date()) or line.audit_id.date_scheduled
            if audit_date and (not ev['last_audit'] or audit_date > ev['last_audit']):
                ev['last_audit'] = audit_date
            if line.result == 'non_conformity' and audit_date and audit_date >= window_start:
                ev['findings'] += 1

        Ncr = self.env['iso.ncr']
        for clause, severity, count in Ncr._read_group(
                [('clause_id', 'in', source_ids), ('state', '!=', 'closed')], ['clause_id', 'severity'], ['__count']):
            for target in sources[clause.id]:
                ev = evidence[target]
                ev['open_ncr'] += count
                if severity in ('major', 'critical'):
                    ev['open_major'] += count
                    if severity == 'critical':
                        ev['open_critical'] = ev.get('open_critical', 0) + count

        for clause, count in self.env['iso.risk']._read_group(
                [('clause_id', 'in', source_ids), ('state', '!=', 'closed')], ['clause_id'], ['__count']):
            for target in sources[clause.id]:
                evidence[target]['risks'] += count
        for clause, count in self.env['iso.objective']._read_group(
                [('clause_id', 'in', source_ids), ('state', '!=', 'draft')], ['clause_id'], ['__count']):
            for target in sources[clause.id]:
                evidence[target]['objectives'] += count
        return evidence, window_start

    def _compute_readiness(self):
        evidence, window_start = self._readiness_evidence()
        for clause in self:
            ev = evidence.get(clause.id) or {}
            clause.doc_count = ev.get('docs', 0)
            clause.last_audit_date = ev.get('last_audit', False)
            clause.audit_finding_count = ev.get('findings', 0)
            clause.open_ncr_count = ev.get('open_ncr', 0)
            clause.open_major_ncr_count = ev.get('open_major', 0)
            clause.risk_count = ev.get('risks', 0)
            clause.objective_count = ev.get('objectives', 0)
            clause.readiness, clause.readiness_notes = clause._readiness_verdict(ev, window_start)

    def _readiness_verdict(self, ev, window_start):
        """Ready: audited inside the window with no open major/critical NCR.
        Gap: an open critical NCR, or no evidence at all. Partial: anything in between."""
        if not self.applicable:
            return 'excluded', _('Excluded from scope')
        if not ev:
            return 'gap', _('Never audited, no effective document')
        notes = []
        audited = ev['last_audit'] and ev['last_audit'] >= window_start
        if not ev['last_audit']:
            notes.append(_('never audited'))
        elif not audited:
            notes.append(_('last audit outside the audit window'))
        if ev.get('open_critical'):
            notes.append(_('%s open critical NCR(s)', ev['open_critical']))
        elif ev['open_major']:
            notes.append(_('%s open major NCR(s)', ev['open_major']))
        if not ev['docs']:
            notes.append(_('no effective document linked'))
        has_evidence = ev['docs'] or ev['last_audit'] or ev['risks'] or ev['objectives']
        if ev.get('open_critical') or not has_evidence:
            verdict = 'gap'
        elif audited and not ev['open_major']:
            verdict = 'ready'
        else:
            verdict = 'partial'
        if verdict == 'ready':
            # ready for audit; remaining notes are advice, not blockers
            return verdict, (_('Audited; %s', ', '.join(notes)) if notes else _('Audited and documented'))
        return verdict, ', '.join(notes).capitalize() if notes else _('Covered')

    def _search_readiness(self, operator, value):
        # Odoo 19 normalises '=' to 'in' with a collection; negations are derived from it
        if operator != 'in':
            return NotImplemented
        values = set(value)
        clauses = self.search([])
        return [('id', 'in', clauses.filtered(lambda c: c.readiness in values).ids)]

    @api.model
    def get_readiness_summary(self):
        """Per-standard readiness counts for the dashboard (standards with any evidence)."""
        clauses = self.search([])
        labels = dict(self._fields['standard']._description_selection(self.env))
        summary = []
        for standard in [s for s, _label in self._fields['standard'].selection]:
            group = clauses.filtered(lambda c: c.standard == standard)
            applicable = group.filtered('applicable')
            if not applicable:
                continue
            counts = {key: len(applicable.filtered(lambda c, k=key: c.readiness == k))
                      for key in ('ready', 'partial', 'gap')}
            if counts['ready'] + counts['partial'] == 0:
                continue  # standard not in use yet: nothing documented or audited
            summary.append({
                'standard': standard,
                'label': labels.get(standard, standard),
                'total': len(applicable),
                'pct': round(counts['ready'] / len(applicable) * 100),
                **counts,
            })
        return summary

    def _action_evidence(self, name, model, domain):
        return {
            'type': 'ir.actions.act_window',
            'name': '%s: %s' % (name, self.display_name),
            'res_model': model,
            'view_mode': 'list,form',
            'domain': domain,
        }

    def action_view_evidence_documents(self):
        self.ensure_one()
        return self._action_evidence(_('Documents'), 'iso.document', [
            ('clause_ids', 'in', (self | self.predecessor_ids).ids)])

    def action_view_evidence_audits(self):
        self.ensure_one()
        return self._action_evidence(_('Audits'), 'iso.audit', [('line_ids.clause_id', '=', self.id)])

    def action_view_evidence_ncrs(self):
        self.ensure_one()
        return self._action_evidence(_('Non-Conformances'), 'iso.ncr', [
            ('clause_id', 'in', (self | self.predecessor_ids).ids)])

    def action_view_evidence_risks(self):
        self.ensure_one()
        return self._action_evidence(_('Risks'), 'iso.risk', [
            ('clause_id', 'in', (self | self.predecessor_ids).ids)])

    @api.model
    def _iso_link_edition_predecessors(self, standard='iso9001_2026', previous='iso9001', renumbered=None):
        """Link each clause of a new edition to the clause of the previous edition it replaces.

        Clauses are matched on their number; ``renumbered`` maps a new clause number to the
        previous numbers it consolidates. Existing links are kept, so this can run again.
        """
        renumbered = renumbered if renumbered is not None else {'10.1': ['10.1', '10.3']}
        previous_clauses = self.with_context(active_test=False).search([('standard', '=', previous)])
        by_code = {c.code: c for c in previous_clauses}
        for clause in self.with_context(active_test=False).search([('standard', '=', standard)]):
            codes = renumbered.get(clause.code, [clause.code])
            matches = self.browse([by_code[code].id for code in codes if code in by_code])
            missing = matches - clause.predecessor_ids
            if missing:
                clause.predecessor_ids = [fields.Command.link(c.id) for c in missing]
