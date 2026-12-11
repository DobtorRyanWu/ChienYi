# -*- coding: utf-8 -*-
"""控台取使用度（小控台第 D 段）：project.project.dash_console_usage()。

跟 dash_console_overview()（console_overview.py）同一套把關：
* 開頭先查呼叫者（env.user，不因 env.su 跳過）是「控台讀取」群組，否則 AccessError；通過後才 sudo 讀；
* **只回數字**（下面的 USAGE_KEYS），不回任何人名、帳號、工程名稱。

數的是「客戶自己的人」近 7 天有沒有在用：
* 有在用的人＝近 7 天登入過（res.users.log），或建過日誌／照片／自主檢查／缺失／留言（create_uid）的人；
* 千溢的人不算：管理員、代操作員（含工程管理者，它隱含代操作員）、控台讀取帳號；系統帳號（OdooBot、公開帳號）也不算。
  被排除的「人」有幾個（不含系統帳號）回在 excluded_users，給你核對名單有沒有漏；
* 日誌填寫率、照片上傳數也只算客戶的人建的——千溢代匯入的日誌與照片不算客戶在用。

日誌填寫率：施工中（且有效）工程，在「昨天往前 7 天」裡的工作天（工程自己的例假日＋政府辦公日曆，跟儀表板同一套），
有幾天有日誌（任何狀態都算，跟「今日日誌」同一條規則）。不含今天：每天 18:30 量的時候，今天的日誌常常還沒寫。
開工日（實際開工日，沒有就契約開工日）在窗口中間的，從開工日起算。
那幾天有年度缺政府辦公日曆 → 丟 DashMissingCalendar（UserError）：整份使用度失敗、控台記原因，不把少算的數字當真。
"""
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.construction_supervision_base.models.res_users import DASH_CONSOLE_READER_XMLID
from odoo.addons.construction_supervision_base.utils.local_date import local_today

USAGE_WINDOW_DAYS = 7
USAGE_KEYS = ('computed_at', 'window_days', 'active_users', 'login_users', 'excluded_users',
              'log_workdays', 'log_filled', 'photo_count')

# 「建過資料」看這幾種單據的建立者（沒裝的模組跳過）
ACTIVITY_MODELS = (
    'daily.log.sheet', 'supervision.photo',
    'general.self.inspection', 'reservation.self.inspection',
    'general.defect.improvement', 'reservation.defect.improvement',
)
COMMENT_MODEL = 'mail.message'
COMMENT_TYPE = 'comment'                 # 人自己留的言（建立單據時自動產生的追蹤紀錄是 notification，不算）
LOGIN_LOG_MODEL = 'res.users.log'        # 每次登入一筆（核心 _update_last_login）
LOG_MODEL = 'daily.log.sheet'
PHOTO_MODEL = 'supervision.photo'
PROJECT_STATE_CONSTRUCTION = 'construction'

# 千溢的人：管理員＋這兩個群組的成員（含封存的帳號：他們以前建的資料也不算客戶的）
STAFF_GROUP_XMLIDS = ('construction_supervision_base.group_operator', DASH_CONSOLE_READER_XMLID)
STAFF_USER_XMLIDS = ('base.user_admin',)
SYSTEM_USER_XMLIDS = ('base.user_root', 'base.public_user')

DENY_MESSAGE = '控台取資料方法只限「控台讀取」帳號呼叫。'


class ProjectProject(models.Model):
    _inherit = 'project.project'

    @api.model
    def dash_console_usage(self):
        """控台取使用度。回傳 USAGE_KEYS 那幾個鍵：時間、天數，其餘都是 0 以上的整數。"""
        # 判定用 env.user：別的帳號 sudo() 進來仍然被拒（sudo 不改 env.user）
        if not self.env.user._dash_is_console_reader():
            raise AccessError(DENY_MESSAGE)
        now = fields.Datetime.now()
        since = now - timedelta(days=USAGE_WINDOW_DAYS)
        today = local_today()
        day_from, day_to = today - timedelta(days=USAGE_WINDOW_DAYS), today - timedelta(days=1)
        staff, system = self._dash_usage_staff()
        excluded = (staff | system).ids
        login = self._dash_usage_creators(LOGIN_LOG_MODEL, [('create_date', '>=', since)], excluded)
        active = set(login)
        for model in ACTIVITY_MODELS:
            if model in self.env:
                active |= self._dash_usage_creators(model, [('create_date', '>=', since)], excluded)
        active |= self._dash_usage_creators(
            COMMENT_MODEL, [('create_date', '>=', since), ('message_type', '=', COMMENT_TYPE)], excluded)
        workdays, filled = self._dash_usage_logs(day_from, day_to, excluded)
        photos = self.env[PHOTO_MODEL].sudo().with_context(active_test=False).search_count(
            [('upload_date', '>=', since), ('create_uid', 'not in', excluded)]) if PHOTO_MODEL in self.env else 0
        return {
            'computed_at': fields.Datetime.to_string(now),
            'window_days': USAGE_WINDOW_DAYS,
            'active_users': len(active),
            'login_users': len(login),
            'excluded_users': len(staff),
            'log_workdays': workdays,
            'log_filled': filled,
            'photo_count': photos,
        }

    @api.model
    def _dash_usage_staff(self):
        """(千溢的人, 系統帳號)：都含封存的帳號。"""
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        staff = Users.browse()
        for xmlid in STAFF_GROUP_XMLIDS:
            group = self.env.ref(xmlid, raise_if_not_found=False)
            if group:
                staff |= group.sudo().with_context(active_test=False).users
        for xmlid in STAFF_USER_XMLIDS:
            staff |= self.env.ref(xmlid, raise_if_not_found=False) or Users
        system = Users.browse()
        for xmlid in SYSTEM_USER_XMLIDS:
            system |= self.env.ref(xmlid, raise_if_not_found=False) or Users
        return staff.with_context(active_test=False), system - staff

    @api.model
    def _dash_usage_creators(self, model, domain, excluded):
        """這個模型裡符合條件的資料，是哪些人建的（{user id}；排除的人不算）。"""
        rows = self.env[model].sudo().with_context(active_test=False)._read_group(
            domain + [('create_uid', 'not in', excluded)], ['create_uid'])
        # hr_presence 把 res.users.log 的 create_uid 改成整數欄位（開發站有裝）：分組拿到的是 id，不是帳號
        return {user if isinstance(user, int) else user.id for user, in rows if user}

    @api.model
    def _dash_usage_projects(self):
        """算日誌填寫率的工程：施工中、有效的（sudo）。"""
        return self.sudo().search([('state', '=', PROJECT_STATE_CONSTRUCTION), ('active', '=', True)], order='id')

    @api.model
    def _dash_usage_logs(self, day_from, day_to, excluded):
        """(工作天數, 其中有日誌的天數)：各工程加總。缺日曆丟 DashMissingCalendar。"""
        projects = self._dash_usage_projects()
        if not projects:
            return 0, 0
        index = self.env['construction.official.calendar']._dash_calendar_index()
        workdays = {}
        for project in projects:
            start = project.actual_start_date or project.contract_start_date
            first = max(day_from, start) if start else day_from
            if first > day_to:
                continue
            project._dash_year_statuses(first, day_to, index)      # 缺年度 → DashMissingCalendar
            rest = project._dash_rest_weekdays()
            workdays[project.id] = {
                first + timedelta(days=i) for i in range((day_to - first).days + 1)
                if project._dash_day_is_workday(first + timedelta(days=i), rest, index)}
        if LOG_MODEL not in self.env:
            return sum(len(days) for days in workdays.values()), 0
        rows = self.env[LOG_MODEL].sudo().with_context(active_test=False)._read_group(
            [('supervision_project_id', 'in', list(workdays)), ('log_date', '>=', day_from), ('log_date', '<=', day_to),
             ('create_uid', 'not in', excluded)],
            ['supervision_project_id', 'log_date:day'])
        filled = sum(1 for project, day in rows if day in workdays.get(project.id, ()))
        return sum(len(days) for days in workdays.values()), filled
