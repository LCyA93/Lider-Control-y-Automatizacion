# -*- coding: utf-8 -*-
"""19.0.2.1.0: document files are restricted to the "Download Controlled Document Files" group.

Existing databases keep their behaviour: every ISO user is given the right through the
ISO User group, so files stay downloadable until "View-only controlled documents" is enabled.
"""

from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['iso.document.version']._iso_default_file_access()
