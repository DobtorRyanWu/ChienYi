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
from odoo import api, models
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



# ── 系統行事曆畫面的「上班時間」（hr_calendar，裝了人事＋行事曆就自動裝）──────────────────
# hr_calendar 用登入者身分讀出席者的員工資料、資源與公司工時；受限帳號（別家公司的人、控台讀取）讀不到
# 別家的，整個畫面跳「存取錯誤」（2026-12-11 段 4 實際登入抓到；審查員再抓到開行程表單的另一個入口）。
# 這類帳號不算上班時間：行事曆不畫灰底、行程表單不標「出席者那時不在班」。不放寬任何讀取範圍。
# 本模組沒有相依 hr_calendar：模組依相依深度載入，本模組比它深，覆寫會蓋在它上面
# （test_partner_switch TestPartnerCalendarView 走網頁同一條呼叫路徑，順序反過來會失敗）。

def _skip_working_hours(env):
    return not env.su and env.user._dash_is_restricted()


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def _get_schedule(self, start_period, stop_period, everybody=False, merge=True):
        # 回空：核心 get_working_hours_for_all_attendees 見空就回 []（不畫灰底）
        if _skip_working_hours(self.env):
            return {}
        return super()._get_schedule(start_period, stop_period, everybody=everybody, merge=merge)


class CalendarEvent(models.Model):
    _inherit = 'calendar.event'

    def _compute_unavailable_partner_ids(self):
        # 核心這裡還會讀公司工時（_get_events_interval），所以整個跳過，不只靠上面的 _get_schedule
        if _skip_working_hours(self.env):
            self.unavailable_partner_ids = False
            return
        return super()._compute_unavailable_partner_ids()
