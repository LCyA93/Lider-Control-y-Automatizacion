# -*- coding: utf-8 -*-
"""19.0.1.4.0: give existing document versions a state (draft / effective / superseded).

Before this release a document had no notion of the revision in force: revising an
approved document put the whole document back to draft. The rules below reconstruct
the revision in force from the existing data, without touching any file, number,
acknowledgment or document state:

* approved document: its latest version is effective, older ones are superseded;
* obsolete document: every version is superseded;
* draft / in review / pending approval with several versions: the latest version is
  the revision being worked on (draft). The one before it was approved when the
  revision started (a new version could only be created from an approved document),
  so it is effective again; older ones are superseded;
* draft / in review / pending approval with a single version: never approved, draft.
"""
import logging

from odoo import SUPERUSER_ID, api
from odoo.addons.iso_compliance.models.iso_lock_mixin import SKIP_LOCK

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {'iso_skip_lock': SKIP_LOCK, 'tracking_disable': True})
    Version = env['iso.document.version']
    states = {'draft': Version, 'effective': Version, 'superseded': Version}

    for doc in env['iso.document'].search([]):
        versions = doc.version_ids.sorted('id')
        if not versions:
            continue
        latest = versions[-1]
        if doc.state == 'approved':
            states['effective'] |= latest
            states['superseded'] |= versions[:-1]
        elif doc.state == 'obsolete':
            states['superseded'] |= versions
        elif len(versions) > 1:
            states['draft'] |= latest
            states['effective'] |= versions[-2]
            states['superseded'] |= versions[:-2]
        else:
            states['draft'] |= latest

    for state, records in states.items():
        if records:
            records.write({'state': state})
    _logger.info(
        'iso_compliance: document version states set (%s effective, %s superseded, %s draft)',
        len(states['effective']), len(states['superseded']), len(states['draft']),
    )
