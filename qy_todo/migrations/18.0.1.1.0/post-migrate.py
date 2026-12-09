# -*- coding: utf-8 -*-
"""1.1.0：獨立待辦的載體從「私人任務」改成「個人待辦收件匣」。

舊版把獨立待辦掛在 qy_todo_host=True 的私人任務上。這裡把那些活動搬到負責人的收件匣，
完成紀錄的「來源」也跟著改，最後刪掉已經空了的載體任務。
欄位 qy_todo_host 已從程式拿掉，但這時資料庫欄位還在（升級收尾才清），所以用 SQL 讀。
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

INBOX_MODEL = 'qy.todo.inbox'
TASK_MODEL = 'project.task'


def _host_task_ids(cr):
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'project_task' AND column_name = 'qy_todo_host'
    """)
    if not cr.fetchone():
        return []
    cr.execute("SELECT id FROM project_task WHERE qy_todo_host")
    return [row[0] for row in cr.fetchall()]


def migrate(cr, version):
    if not version:
        return
    host_ids = _host_task_ids(cr)
    if not host_ids:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Inbox = env[INBOX_MODEL]
    inbox_model_id = env['ir.model']._get_id(INBOX_MODEL)

    # 1. 活動（含已完成封存的）搬到負責人的收件匣
    cr.execute("""
        SELECT id, user_id FROM mail_activity
         WHERE res_model = %s AND res_id = ANY(%s)
    """, (TASK_MODEL, host_ids))
    moved = 0
    for activity_id, user_id in cr.fetchall():
        inbox = Inbox._qy_get_for_user(env['res.users'].browse(user_id))
        cr.execute("""
            UPDATE mail_activity
               SET res_model_id = %s, res_model = %s, res_id = %s, res_name = %s
             WHERE id = %s
        """, (inbox_model_id, INBOX_MODEL, inbox.id, inbox.name, activity_id))
        moved += 1

    # 2. 完成／取消紀錄的來源改指向負責人的收件匣
    cr.execute("""
        SELECT id, user_id FROM qy_todo_log
         WHERE res_model = %s AND res_id = ANY(%s)
    """, (TASK_MODEL, host_ids))
    for log_id, user_id in cr.fetchall():
        inbox = Inbox._qy_get_for_user(env['res.users'].browse(user_id))
        cr.execute("UPDATE qy_todo_log SET res_model = %s, res_id = %s, res_name = %s WHERE id = %s",
                   (INBOX_MODEL, inbox.id, inbox.name, log_id))

    # 3. 載體任務已經沒有待辦了，刪掉（不刪會留在「專案／待辦事項」裡當空殼）
    env.invalidate_all()
    hosts = env[TASK_MODEL].with_context(active_test=False).browse(host_ids).exists()
    hosts.unlink()
    _logger.info('qy_todo 1.1.0：%s 筆獨立待辦搬到個人收件匣，刪掉 %s 筆載體任務', moved, len(hosts))
