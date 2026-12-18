# -*- coding: utf-8 -*-
"""19.0.2.2.0: ISO 9001:2026 added next to ISO 9001:2015.

The 2026 clause library and checklist are created by the module data. Existing databases
keep ISO 9001:2015 as the standard preselected on new audits until a Quality Manager
switches it in Settings, and each 2026 clause is linked to the 2015 clause it replaces so
existing evidence counts toward 2026 readiness.
"""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    ICP = env['ir.config_parameter']
    if not ICP.get_param('iso_compliance.default_standard'):
        ICP.set_param('iso_compliance.default_standard', 'iso9001')
    env['iso.standard.clause']._iso_link_edition_predecessors()
