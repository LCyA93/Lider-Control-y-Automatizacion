# -*- coding: utf-8 -*-

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

PERIOD_MONTHS = {
    '1m': 1,
    '3m': 3,
    '6m': 6,
    '12m': 12,
}


class IsoNcrDashboard(models.Model):
    _inherit = 'iso.ncr'

    @api.model
    def get_dashboard_data(self, period='6m'):
        """Aggregate KPIs for the ISO Compliance dashboard in a handful of queries.

        :param period: one of '1m', '3m', '6m', '12m', 'all'. Bounds the NCR trend
            chart and the closure-rate KPI; the "open now" snapshot KPIs (open NCRs,
            overdue CAPA, audits due, docs due) are always as-of-today regardless.
        """
        Ncr = self.env['iso.ncr']
        Capa = self.env['iso.capa']
        Audit = self.env['iso.audit']
        Document = self.env['iso.document']
        today = fields.Date.context_today(self)

        months = PERIOD_MONTHS.get(period, 6)
        date_from = False if period == 'all' else today - relativedelta(months=months)
        period_domain = [('date_detected', '>=', fields.Date.to_string(date_from))] if date_from else []

        open_ncrs = Ncr.search_count([('state', '!=', 'closed')])
        total_ncrs_period = Ncr.search_count(period_domain)
        closed_ncrs_period = Ncr.search_count(period_domain + [('state', '=', 'closed')])
        critical_open = Ncr.search_count([('state', '!=', 'closed'), ('severity', '=', 'critical')])

        overdue_capas = Capa.search_count([
            ('state', '=', 'pending_verification'),
            ('effectiveness_check_date', '<', today),
        ])
        open_capas = Capa.search_count([('state', '!=', 'closed')])

        audits_due = Audit.search_count([
            ('state', 'in', ('draft', 'scheduled')),
            ('date_scheduled', '<=', fields.Date.to_string(today)),
        ])
        audits_in_progress = Audit.search_count([('state', '=', 'in_progress')])

        docs_review_due = Document.search_count([
            ('state', '=', 'approved'),
            ('review_date', '<=', fields.Date.to_string(today)),
        ])
        docs_total = Document.search_count([])

        open_risks_high = self.env['iso.risk'].search_count([
            ('state', '!=', 'closed'), ('risk_level', 'in', ('high', 'critical')),
        ])
        objectives_off_track = self.env['iso.objective'].search_count([('state', '=', 'missed')])
        overdue_complaints = self.env['iso.complaint'].search_count([
            ('state', 'in', ('new', 'acknowledged')),
            ('date_responded', '=', False),
            ('response_due_date', '<', fields.Datetime.to_string(fields.Datetime.now())),
        ])
        # same verdict as the equipment register: overdue by date, never calibrated, or
        # failed its latest calibration
        equipment_overdue = len(self.env['iso.equipment'].search([('state', '=', 'active')]).filtered(
            lambda e: e.calibration_status == 'overdue'))

        # NCR by severity (open, current snapshot — not period-bound)
        # Raw SQL bypasses ir.rule, so the multi-company domain is applied by hand here to
        # match what the ORM searches above already enforce.
        allowed_company_ids = tuple(self.env.companies.ids)
        self.env.cr.execute("""
            SELECT severity, COUNT(*) AS count
            FROM iso_ncr
            WHERE state != 'closed'
              AND (company_id IS NULL OR company_id IN %s)
            GROUP BY severity
        """, (allowed_company_ids,))
        ncr_by_severity = {r['severity']: r['count'] for r in self.env.cr.dictfetchall()}

        # NCR trend, bounded by the selected period
        if date_from:
            self.env.cr.execute("""
                SELECT to_char(date_trunc('month', date_detected), 'YYYY-MM') AS month,
                       COUNT(*) AS count
                FROM iso_ncr
                WHERE date_detected >= %s
                  AND (company_id IS NULL OR company_id IN %s)
                GROUP BY 1
                ORDER BY 1
            """, (fields.Date.to_string(date_from), allowed_company_ids))
        else:
            self.env.cr.execute("""
                SELECT to_char(date_trunc('month', date_detected), 'YYYY-MM') AS month,
                       COUNT(*) AS count
                FROM iso_ncr
                WHERE company_id IS NULL OR company_id IN %s
                GROUP BY 1
                ORDER BY 1
            """, (allowed_company_ids,))
        ncr_trend = [{'month': r['month'], 'count': r['count']} for r in self.env.cr.dictfetchall()]

        compliance_rate = round((closed_ncrs_period / total_ncrs_period * 100), 1) if total_ncrs_period else 100.0

        period_ncrs = Ncr.search(period_domain)
        total_copq = sum(period_ncrs.mapped('cost_estimate')) + sum(period_ncrs.capa_ids.mapped('cost_estimate'))

        # training matrix: the report model is auditor-only, the headline figure is for everyone
        company_domain = ['|', ('company_id', '=', False), ('company_id', 'in', self.env.companies.ids)]
        training = self.env['iso.training.status'].sudo()._read_group(
            company_domain, [], ['done_count:sum', 'pending_count:sum'])
        training_done, training_pending = training[0] if training else (0, 0)
        training_done, training_pending = training_done or 0, training_pending or 0
        training_total = training_done + training_pending
        training_rate = round(training_done / training_total * 100, 1) if training_total else None
        my_training = Document.search_count([('is_training_pending_for_me', '=', True)])

        readiness = self.env['iso.standard.clause'].get_readiness_summary()

        recent_ncrs = Ncr.search([], order='date_detected desc, id desc', limit=8)
        recent_ncr_data = [{
            'id': ncr.id,
            'name': ncr.name,
            'description': (ncr.description or '')[:80],
            'severity': ncr.severity,
            'state': ncr.state,
            'date_detected': fields.Date.to_string(ncr.date_detected) if ncr.date_detected else '',
        } for ncr in recent_ncrs]

        return {
            'period': period,
            'open_ncrs': open_ncrs,
            'closed_ncrs': closed_ncrs_period,
            'total_ncrs': total_ncrs_period,
            'critical_open': critical_open,
            'overdue_capas': overdue_capas,
            'open_capas': open_capas,
            'audits_due': audits_due,
            'audits_in_progress': audits_in_progress,
            'docs_review_due': docs_review_due,
            'docs_total': docs_total,
            'open_risks_high': open_risks_high,
            'objectives_off_track': objectives_off_track,
            'overdue_complaints': overdue_complaints,
            'equipment_overdue': equipment_overdue,
            'ncr_by_severity': ncr_by_severity,
            'ncr_trend': ncr_trend,
            'compliance_rate': compliance_rate,
            'total_copq': total_copq,
            'currency_symbol': self.env.company.currency_id.symbol,
            'recent_ncrs': recent_ncr_data,
            'training_rate': training_rate,
            'training_pending': training_pending,
            'my_training': my_training,
            'can_see_training_matrix': self.env.user.has_group('iso_compliance.group_iso_auditor'),
            'readiness': readiness,
        }

    @api.model
    def _cron_send_weekly_digest(self):
        group = self.env.ref('iso_compliance.group_iso_manager', raise_if_not_found=False)
        if not group:
            return
        managers = group.all_user_ids.filtered(lambda u: u.email and u.active and not u.share)
        if not managers:
            return
        data = self.get_dashboard_data(period='6m')
        body = self.env['ir.qweb']._render('iso_compliance.weekly_digest_body', {'data': data})
        self.env['mail.mail'].sudo().create({
            'subject': _('ISO Compliance Weekly Digest'),
            'body_html': body,
            'email_to': ','.join(managers.mapped('email')),
            'auto_delete': True,
        }).send()
