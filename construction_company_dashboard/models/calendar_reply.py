# -*- coding: utf-8 -*-
"""權限開關表段 3（2026-12-11 使用者：已知限制 2「被邀請時不能按接受／婉拒」→「做」）。

別家公司的人（內部受限帳號：後台老闆、主管與舊的營造廠主管）被邀請參加行程時，回覆邀請（接受／婉拒／不確定）。

核心的回覆是改出席者的狀態，而 calendar.attendee.write 會查行程的「改」（calendar_attendee.py write），
回覆接受／婉拒時還會在行程上留一句話（message_post，也要行程的「改」）。別家公司的人只能改自己主辦的行程
（rule_scope SWITCH_WRITE_SPEC 'calendar.event'），所以回覆不了。

段 3 第 1 輪審查曾把行程的「改」放寬到被邀請的行程，第 2 輪重現：核心的待辦（mail.activity._check_access）、
追蹤者（message_subscribe／unsubscribe）會拿行程的「改」當通行證 → 撤回。這次改在這裡插手，行程的權限一格都不放寬：

* 只有「回覆自己的那一列」：每一列出席者的聯絡人都要是本人；
* 本人要讀得到這個行程（讀取範圍：主辦人或被邀請的、表上「待辦與行事曆」的「查」有開）；
* 通過後以 sudo 跑核心的回覆（改狀態＋留那一句）。沒有其他欄位、其他行程會被動到。

不是別家公司的人（監造方、前台帳號、sudo）照核心原樣。
"""
from odoo import models
from odoo.exceptions import AccessError


class CalendarAttendee(models.Model):
    _inherit = 'calendar.attendee'

    def _dash_invitee_reply_target(self):
        """別家公司的人回覆自己的邀請：檢查通過回 sudo 版本；不是別家公司的人回 None（照核心）。"""
        if not self or not self._dash_partner_kind():
            return None     # 空的照核心（核心對空集合什麼都不做）
        partner = self.env.user.partner_id
        if any(attendee.partner_id != partner for attendee in self.sudo()):
            raise AccessError(self.env._('權限開關表：只能回覆自己的邀請。'))
        # 以本人身分查：出席者與行程都要在讀取範圍內（含表上「查」有沒有開）
        self.check_access('read')
        self.sudo().event_id.with_env(self.env).check_access('read')
        return self.sudo()

    def do_tentative(self):
        target = self._dash_invitee_reply_target()
        return super().do_tentative() if target is None else super(CalendarAttendee, target).do_tentative()

    def do_accept(self):
        target = self._dash_invitee_reply_target()
        return super().do_accept() if target is None else super(CalendarAttendee, target).do_accept()

    def do_decline(self):
        target = self._dash_invitee_reply_target()
        return super().do_decline() if target is None else super(CalendarAttendee, target).do_decline()
