# -*- coding: utf-8 -*-


def schedule_reminder_once(record, type_xmlid, legacy_summary, summary, note, user_id):
    """Schedule a reminder activity on ``record`` unless one is already pending.

    A pending reminder is an open activity of the dedicated ``type_xmlid`` type. Before
    v19.0.1.4.0 reminders were plain To-Dos, so an open To-Do whose summary is the old
    reminder text also counts; that avoids a second reminder right after upgrading.
    Returns True when a new activity was scheduled.
    """
    env = record.env
    activity_type = env.ref(type_xmlid, raise_if_not_found=False)
    todo = env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
    Activity = env['mail.activity']
    base = [('res_model', '=', record._name), ('res_id', '=', record.id)]
    if activity_type and Activity.search_count(base + [('activity_type_id', '=', activity_type.id)]):
        return False
    if todo and Activity.search_count(base + [
        ('activity_type_id', '=', todo.id),
        ('summary', 'in', list({legacy_summary, env._(legacy_summary)})),
    ]):
        return False
    record.activity_schedule(
        type_xmlid if activity_type else 'mail.mail_activity_data_todo',
        summary=summary,
        note=note,
        user_id=user_id,
    )
    return True
