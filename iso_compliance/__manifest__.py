# -*- coding: utf-8 -*-
{
    'name': 'ISO Compliance: QMS, Audits, NCR/CAPA & Document Control',
    'version': '19.0.2.3.0',
    'category': 'Manufacturing/Quality',
    'summary': (
        'ISO 9001:2026 and ISO 9001:2015 quality management system, QMS, ISO compliance, internal audit '
        'management, audit checklist, audit scheduling, non-conformance report, NCR, '
        'corrective action, preventive action, CAPA, 5 whys root cause analysis, root cause '
        'analysis, document control, SOP management, work instructions, controlled documents, '
        'document approval workflow, document revision history, training acknowledgment, '
        'compliance dashboard, quality KPI, quality manager, quality management software, '
        'ISO 9001 software, ISO 14001, ISO 45001, quality audit software, internal audit '
        'software, non-conformity management, effectiveness verification, audit trail, '
        'compliance officer, quality assurance, quality control, manufacturing quality, '
        'pharmaceutical quality, aerospace quality, construction quality, quality management '
        'system Odoo, Odoo QMS, Odoo ISO, Odoo compliance module, Odoo audit module, Odoo 19'
    ),
    'description': """
ISO Compliance: Quality Management System for Odoo 19
======================================================

Enterprise-grade Quality Management System built for ISO 9001:2026 and ISO 9001:2015 compliance,
covering manufacturing, construction, pharmaceuticals, aerospace and any
organization that needs a structured, auditable QMS.

**Dashboard & Analytics**

* Real-time KPIs: open NCRs, overdue CAPAs, audits due, document review backlog
* Trend charts for NCR volume, CAPA closure rate and audit compliance
* Executive summary of overall compliance rate

**Audit Management**

* Schedule internal, external and supplier audits against reusable ISO 9001
  checklist templates
* Calendar, Kanban and List views for planning and execution
* Score each checklist line as Compliant / Non-Conformity / Observation / N/A
* One-click generation of a Non-Conformance Report from a failed checklist line

**Non-Conformance (NCR) & CAPA**

* Severity classification (Minor / Major / Critical) and multiple sources
  (audit, customer complaint, internal, supplier)
* Structured 5 Whys root cause analysis
* Corrective / Preventive Action plans with tasks (integrates with the Project app)
* Automatic 30-day effectiveness-verification reminder
* Activity & email notifications to the responsible quality manager

**Document Control**

* Controlled documents (SOP, Work Instruction, Form, Policy) with full
  version/revision history
* Draft → Review → Approved → Obsolete approval workflow
* Employee training acknowledgment tracking per document version
* Automatic review-date reminders
* The approved revision stays in force while a new revision is drafted and reviewed
* Optional view-only mode: users read the revision in force in an in-browser viewer
  with download and print disabled and a watermark with their name and the date; only
  Quality Managers and authorised users can download files or open superseded revisions

**Record Integrity**

* Approved documents, closed NCRs/CAPAs, completed audits and closed management
  reviews are locked against editing (ISO 9001 clause 7.5.3)
* Quality Managers can reopen a locked record; every reopening is logged

**ISO 9001:2026**

* ISO 9001:2026 clause library and internal audit checklist, side by side with
  ISO 9001:2015 for the transition period
* Each 2026 clause is linked to the 2015 clause it replaces: existing documents, risks,
  objectives and NCRs count toward 2026 readiness without re-linking
* Choose the edition preselected on new audits in Settings

All records are ISO clause-referenced so audits, non-conformities
and documents can be traced back to the standard requirement they support.
    """,
    'author': 'Odoo DevHouse',
    'website': 'https://apps.odoo.com/apps/modules/browse?author=Odoo%20DevHouse',
    'license': 'OPL-1',
    'images': ['static/description/main_screenshot.png'],
    'price': 750,
    'currency': 'USD',
    'depends': [
        'base',
        'mail',
        'project',
        'portal',
    ],
    'data': [
        'security/iso_security.xml',
        'security/ir.model.access.csv',
        'data/iso_sequence_data.xml',
        'data/iso_activity_type_data.xml',
        'data/iso_cron_data.xml',
        'data/iso_digest_template.xml',
        'data/mail_template_data.xml',
        'data/iso_standard_clause_data.xml',
        'data/iso_standard_clause_9001_2026_data.xml',
        'data/iso_audit_template_data.xml',
        'data/iso_document_file_access_data.xml',
        'views/iso_standard_clause_views.xml',
        'views/iso_audit_template_views.xml',
        'views/iso_audit_programme_views.xml',
        'views/iso_audit_views.xml',
        'views/iso_ncr_views.xml',
        'views/iso_capa_views.xml',
        'views/iso_document_views.xml',
        'views/iso_risk_views.xml',
        'views/iso_objective_views.xml',
        'views/iso_supplier_views.xml',
        'views/iso_complaint_views.xml',
        'views/iso_management_review_views.xml',
        'views/iso_equipment_views.xml',
        'views/iso_audit_trail_views.xml',
        'views/iso_training_views.xml',
        'views/portal_templates.xml',
        'views/iso_document_viewer_templates.xml',
        'views/iso_dashboard_action.xml',
        'views/res_config_settings_views.xml',
        'views/iso_compliance_menus.xml',
        'report/iso_ncr_report.xml',
        'report/iso_ncr_report_templates.xml',
        'report/iso_audit_report.xml',
        'report/iso_audit_report_templates.xml',
        'report/iso_capa_report.xml',
        'report/iso_capa_report_templates.xml',
        'report/iso_document_report.xml',
        'report/iso_document_report_templates.xml',
        'report/iso_signature_block_templates.xml',
        'report/iso_readiness_report.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'iso_compliance/static/src/dashboard/iso_dashboard.css',
            'iso_compliance/static/src/dashboard/iso_dashboard.js',
            'iso_compliance/static/src/dashboard/iso_dashboard.xml',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
}
