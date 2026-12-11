# -*- coding: utf-8 -*-
"""控台取使用度 dash_console_usage()（小控台第 D 段）。

鎖住：
1. 非控台讀取帳號呼叫被拒（含別的帳號 sudo() 進來）；回傳的鍵是測試這邊獨立寫的白名單，全是數字，沒有人名。
2. 「有在用的人」：只登入、只建資料的都算；千溢的人（管理員、代操作員、控台讀取）不算；超過 7 天的不算。
3. 日誌填寫率：昨天往前 7 天的工作天、開工日在中間從開工日算、今天不算、千溢建的日誌不算、例假日的日誌不算。

庫裡本來就有別的資料（複本庫），所以人數、照片數看「做了這件事之後多幾個」；日誌填寫率把工程限定在夾具的一個工程。
"""
import json
from datetime import date, timedelta
from unittest.mock import patch

from freezegun import freeze_time

from odoo import fields, models
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .test_scope_rules import PNG_B64, DashScopeCase

# 測試這邊獨立寫一份（不 import 實作常數）
EXPECT_KEYS = {'computed_at', 'window_days', 'active_users', 'login_users', 'excluded_users',
               'log_workdays', 'log_filled', 'photo_count'}
EXPECT_WINDOW = 7
DENY_TEXT = '控台取資料方法只限「控台讀取」帳號呼叫'
OPERATOR_GROUP = 'construction_supervision_base.group_operator'
# 凍結時間：UTC 04:00＝台灣 2026-11-11（週三）12:00；窗口＝11-04（三）～11-10（二）
FROZEN_NOW = '2026-11-11 04:00:00'
TODAY = date(2026, 11, 11)
WINDOW = [TODAY - timedelta(days=i) for i in range(EXPECT_WINDOW, 0, -1)]
SAT, SUN = 5, 6
OLD_DAYS = 8                     # 超過窗口的天數


def oracle_workdays(days, special):
    """參考實作：週六日休、國定假日休、補行上班日上班、勞動節休（跟 test_workday 的 oracle 同規則）。"""
    def is_workday(day):
        if (day.month, day.day) == (5, 1):
            return False
        kind = special.get(day)
        if kind == 'holiday':
            return False
        if kind == 'makeup_workday':
            return True
        return day.weekday() not in (SAT, SUN)
    return [day for day in days if is_workday(day)]


@tagged('post_install', '-at_install', 'construction_company_dashboard')
class TestConsoleUsage(DashScopeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.operator = cls._user('dash_usage_operator', ['base.group_user', OPERATOR_GROUP],
                                 company=cls.co_s, companies=cls.co_s)
        cls.special = {r.date: r.day_type for r in cls.env['construction.official.calendar'].search([])}

    # ── 工具 ───────────────────────────────────────────────────────────
    def _usage(self, only=None):
        """以控台讀取帳號叫；only＝日誌填寫率只算這幾個工程。"""
        Project = self.env['project.project'].with_user(self.console)
        if only is None:
            return Project.dash_console_usage()

        def fixture_only(model):
            return model.sudo().browse(only.ids)
        with patch.object(type(self.env['project.project']), '_dash_usage_projects', fixture_only):
            return Project.dash_console_usage()

    def _login(self, user, days_ago=0):
        log = self.env['res.users.log'].with_user(user).sudo().create({})
        if days_ago:
            self._age(log, days_ago)
        return log

    def _age(self, record, days_ago):
        """把建立時間往前推（create_date 不能用 ORM 寫）。"""
        when = fields.Datetime.now() - timedelta(days=days_ago)
        self.env.cr.execute(f'UPDATE "{record._table}" SET create_date = %s WHERE id IN %s', [when, tuple(record.ids)])
        record.invalidate_recordset(['create_date'])

    def _inspection(self, user):
        return self.env['general.self.inspection'].with_user(user).sudo().create({
            'project_id': self.p_a.id, 'name': 'DASH-USAGE', 'inspection_type_id': self.itype.id,
            'sub_project_name': 'DASH', 'inspection_date': fields.Date.today(),
            'contractor_company_id': self.co_a.id})

    def _photo(self, user):
        att = self.env['ir.attachment'].create({
            'name': 'dash.png', 'datas': PNG_B64, 'mimetype': 'image/png', 'public': False,
            'res_model': 'supervision.photo'})
        return self.env['supervision.photo'].with_user(user).sudo().create({
            'project_id': self.p_a.id, 'attachment_id': att.id, 'contractor_company_id': self.co_a.id})

    def _log(self, user, day):
        return self.env['daily.log.sheet'].with_user(user).sudo().create({
            'supervision_project_id': self.p_a.id, 'employee_id': self.employee.id, 'log_date': day,
            'contractor_company_id': self.co_a.id})

    @staticmethod
    def _delta(after, before):
        return {key: after[key] - before[key] for key in EXPECT_KEYS - {'computed_at', 'window_days'}}

    # ── 1. 誰能呼叫、回什麼 ───────────────────────────────────────────────
    def test_non_console_users_rejected(self):
        """監造方、營造廠主管、前台、管理者、代操作員都被拒；別人 sudo() 進來也一樣（判定看 env.user）。"""
        admin = self.env.ref('base.user_admin')
        for user in (self.sup, self.mgr_a, self.portal_a, admin, self.operator):
            with self.assertRaises(AccessError, msg=user.login) as ctx:
                self.env['project.project'].with_user(user).dash_console_usage()
            self.assertIn(DENY_TEXT, str(ctx.exception), user.login)
            with self.assertRaises(AccessError, msg=f'{user.login} sudo') as ctx:
                self.env['project.project'].with_user(user).sudo().dash_console_usage()
            self.assertIn(DENY_TEXT, str(ctx.exception), f'{user.login} sudo')

    def test_keys_are_numbers_only(self):
        """鍵恰好是白名單；除了時間都是 0 以上的整數；登入的人 ≤ 有在用的人、有日誌的天 ≤ 工作天；沒有任何人名。"""
        self._login(self.portal_a)
        self._inspection(self.mgr_a)
        result = self._usage()
        self.assertEqual(set(result), EXPECT_KEYS)
        self.assertEqual(result['window_days'], EXPECT_WINDOW)
        self.assertIsInstance(result['computed_at'], str)
        for key in EXPECT_KEYS - {'computed_at'}:
            self.assertIsInstance(result[key], int, key)
            self.assertNotIsInstance(result[key], bool, key)
            self.assertGreaterEqual(result[key], 0, key)
        self.assertLessEqual(result['login_users'], result['active_users'])
        self.assertLessEqual(result['log_filled'], result['log_workdays'])
        text = json.dumps(result, ensure_ascii=False)
        for user in (self.portal_a, self.mgr_a, self.console):
            self.assertNotIn(user.login, text)

    def test_login_log_create_uid_as_integer(self):
        """hr_presence 把 res.users.log 的 create_uid 改成整數欄位（開發站有裝）：分組拿到的是 id，也要算得到人。

        不管這個庫有沒有裝 hr_presence，都把登入紀錄的分組結果換成 id 來驗。
        """
        Log = type(self.env['res.users.log'])
        real = Log._read_group

        def as_ids(model, domain, groupby=(), *args, **kwargs):
            rows = real(model, domain, groupby, *args, **kwargs)
            return [tuple(value.id if isinstance(value, models.BaseModel) else value for value in row) for row in rows]
        with patch.object(Log, '_read_group', as_ids):
            before = self._usage()
            self._login(self.mgr_a)
            delta = self._delta(self._usage(), before)
        self.assertEqual((delta['active_users'], delta['login_users']), (1, 1))

    # ── 2. 有在用的人 ─────────────────────────────────────────────────────
    def test_login_only_and_create_only_both_count(self):
        """只登入（mgr_a）、只建資料（portal_a）都算有在用；登入人數只算 mgr_a。"""
        before = self._usage()
        self._login(self.mgr_a)
        self._inspection(self.portal_a)
        delta = self._delta(self._usage(), before)
        self.assertEqual((delta['active_users'], delta['login_users']), (2, 1))

    def test_same_person_counted_once(self):
        """同一個人登入兩次又建了照片、檢查、留言：只算一個人；照片算一張。"""
        before = self._usage()
        self._login(self.portal_a)
        self._login(self.portal_a)
        self._photo(self.portal_a)
        self._inspection(self.portal_a)
        self.p_a.with_user(self.portal_a).sudo().message_post(body='DASH 留言', message_type='comment')
        delta = self._delta(self._usage(), before)
        self.assertEqual((delta['active_users'], delta['login_users'], delta['photo_count']), (1, 1, 1))

    def test_comment_counts(self):
        """只留言（沒登入紀錄、沒建單據）也算有在用；系統自動產生的追蹤紀錄不算。"""
        before = self._usage()
        self.p_a.with_user(self.mgr_a).sudo().message_post(body='DASH 留言', message_type='comment')
        self.p_a.with_user(self.sup).sudo().message_post(body='DASH 通知', message_type='notification')
        delta = self._delta(self._usage(), before)
        self.assertEqual(delta['active_users'], 1, '只有留言的 mgr_a；sup 那筆是 notification')

    def test_staff_not_counted(self):
        """代操作員、控台讀取、管理員：登入、建資料、上傳照片都不算；excluded_users 多了這次新增的代操作員。"""
        before = self._usage()
        extra = self._user('dash_usage_operator2', ['base.group_user', OPERATOR_GROUP],
                           company=self.co_s, companies=self.co_s)
        admin = self.env.ref('base.user_admin')
        for user in (self.operator, extra, self.console, admin):
            self._login(user)
            self._inspection(user)
            self._photo(user)
        delta = self._delta(self._usage(), before)
        self.assertEqual((delta['active_users'], delta['login_users'], delta['photo_count']), (0, 0, 0))
        self.assertEqual(delta['excluded_users'], 1, '新增的代操作員要算進被排除的人數')

    def test_archived_staff_still_excluded(self):
        """封存的代操作員以前建的資料也不算客戶的（歸屬判斷要含封存帳號）。"""
        before = self._usage()
        self._inspection(self.operator)
        self.operator.active = False
        delta = self._delta(self._usage(), before)
        self.assertEqual(delta['active_users'], 0)

    def test_old_activity_not_counted(self):
        """8 天前的登入、單據、照片都不算；7 天內的算。"""
        before = self._usage()
        self._login(self.mgr_a, days_ago=OLD_DAYS)
        self._age(self._inspection(self.mgr_a), OLD_DAYS)
        photo = self._photo(self.mgr_a)
        self.env.cr.execute('UPDATE supervision_photo SET upload_date = %s WHERE id = %s',
                            [fields.Datetime.now() - timedelta(days=OLD_DAYS), photo.id])
        self._age(photo, OLD_DAYS)
        self.env.invalidate_all()
        delta = self._delta(self._usage(), before)
        self.assertEqual((delta['active_users'], delta['login_users'], delta['photo_count']), (0, 0, 0))
        self._login(self.mgr_a, days_ago=EXPECT_WINDOW - 1)
        delta = self._delta(self._usage(), before)
        self.assertEqual((delta['active_users'], delta['login_users']), (1, 1))

    # ── 3. 日誌填寫率 ─────────────────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_log_fill_rate(self):
        """昨天往前 7 天的工作天；週末的、今天的、千溢建的日誌不算。"""
        expected = oracle_workdays(WINDOW, self.special)
        self.assertEqual(len(expected), 5, '夾具假設：11-04～11-10 有 5 個工作天（週末兩天）')
        weekend = next(day for day in WINDOW if day.weekday() == SAT)
        self.p_a.write({'actual_start_date': False, 'contract_start_date': date(2026, 1, 1)})
        self._log(self.portal_a, expected[0])
        self._log(self.portal_a, expected[1])
        self._log(self.portal_a, weekend)               # 例假日的日誌：不算
        self._log(self.portal_a, TODAY)                 # 今天：不在窗口
        self._log(self.operator, expected[2])           # 千溢建的：不算
        result = self._usage(only=self.p_a)
        self.assertEqual((result['log_workdays'], result['log_filled']), (5, 2))

    @freeze_time(FROZEN_NOW)
    def test_log_fill_rate_starts_at_start_date(self):
        """開工日在窗口中間：從開工日起算（實際開工日優先於契約開工日）。"""
        self.p_a.write({'contract_start_date': date(2026, 1, 1), 'actual_start_date': date(2026, 11, 9)})
        result = self._usage(only=self.p_a)
        expected = oracle_workdays([day for day in WINDOW if day >= date(2026, 11, 9)], self.special)
        self.assertEqual((result['log_workdays'], result['log_filled']), (len(expected), 0))
        self.p_a.write({'actual_start_date': TODAY})
        self.assertEqual(self._usage(only=self.p_a)['log_workdays'], 0, '今天才開工：窗口裡沒有工作天')

    @freeze_time(FROZEN_NOW)
    def test_only_construction_projects(self):
        """預設只算施工中、有效的工程（不靠 patch：看真的那支 _dash_usage_projects）。"""
        self.p_b.active = False
        self.r_shared.state = 'suspended'
        projects = self.env['project.project'].with_user(self.console).sudo()._dash_usage_projects()
        self.assertTrue(projects, '夾具的工程都是施工中')
        self.assertTrue(all(p.state == 'construction' and p.active for p in projects))
        self.assertNotIn(self.p_b, projects, '封存的不算')
        self.assertNotIn(self.r_shared, projects, '停工的不算')
        self.assertIn(self.p_a, projects)
