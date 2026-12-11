# -*- coding: utf-8 -*-
"""客戶使用度與每週摘要（第 D 段）。

鎖住：
1. replace_usage／record_usage_failure／weekly_digest_text 只有拉資料帳號能叫；使用度欄位手動改一律拒。
2. 整份檢查：鍵、天數、整數、登入 ≤ 有在用、已填 ≤ 應填、時間；不合格不寫、記失敗、舊數字保留。
3. 每天一筆（同一天重跑蓋掉）；「客戶使用度」頁跟上週比、近 4 週折線、沒有工作天寫 None。
4. 每週摘要：紅／黃燈天數、換版天數、使用度跟上週比；Discord 那則不超過 1900 字、連結一定在；報表網頁印得出來。
"""
from datetime import date
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged

from .test_console_health import MANAGER, PULLER, VIEWER, make_lights, make_module, make_payload, make_site

# 跟 tools/console_agent/pull_overview.py 的 USAGE_KEYS 相同（測試這邊獨立寫一份）
COUNTS = {'active_users': 5, 'login_users': 3, 'excluded_users': 4, 'log_workdays': 10, 'log_filled': 8,
          'photo_count': 21}
SOURCE_CODE = 'test_weekly'
HOST = '主機'
DIGEST_MAX = 1900                       # 跟 pull_health.py 的 DIGEST_TEXT_MAX 相同
WEEK_END = date(2026, 11, 15)           # 週日；一週＝11-09（一）～11-15（日）


def usage(day=11, hour=10, **overrides):
    """2026-11-<day> 的使用度（UTC 10:30＝台灣 18:30）。"""
    row = dict(COUNTS, computed_at=f'2026-11-{day:02d} {hour:02d}:30:00', window_days=7)
    row.update(overrides)
    return row


@tagged('post_install', '-at_install', 'construction_console')
class TestConsoleUsage(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.puller = Users.create({'name': '拉資料', 'login': 'console_puller_usage',
                                   'groups_id': [(6, 0, [cls.env.ref(PULLER).id])]})
        cls.viewer = Users.create({'name': '控台檢視', 'login': 'console_viewer_usage',
                                   'groups_id': [(6, 0, [cls.env.ref(VIEWER).id])]})
        cls.manager = Users.create({'name': '控台管理', 'login': 'console_manager_usage',
                                    'groups_id': [(6, 0, [cls.env.ref(MANAGER).id])]})
        Tenant = cls.env['console.tenant']
        cls.jt = Tenant.create({'name': '任泰', 'db_name': 'db_jt'})
        cls.th = Tenant.create({'name': '泰和', 'db_name': 'db_th'})
        cls.source = cls.env['console.health.source'].create({'name': '測試來源', 'code': SOURCE_CODE})

    def _put(self, tenant, payload):
        return tenant.with_user(self.puller).replace_usage(payload)

    def _board_row(self, tenant):
        self.env.invalidate_all()
        rows = self.env['console.tenant'].with_user(self.viewer).get_usage_board()['rows']
        return next(row for row in rows if row['id'] == tenant.id)

    # ── 1. 誰能寫 ────────────────────────────────────────────────────────
    def test_only_puller_writes(self):
        for user in (self.viewer, self.manager):
            with self.assertRaises(AccessError, msg=user.login):
                self.jt.with_user(user).replace_usage(usage())
            with self.assertRaises(AccessError, msg=user.login):
                self.jt.with_user(user).record_usage_failure('x')
            with self.assertRaises(AccessError, msg=user.login):
                self.source.with_user(user).weekly_digest_text()

    def test_manual_write_rejected(self):
        """管理也不能手動改數字與狀態（只由拉資料程式寫）。"""
        for vals in ({'active_users': 99}, {'usage_success_at': '2026-11-11 00:00:00'}, {'usage_failure_reason': 'x'}):
            with self.assertRaises(AccessError, msg=vals):
                self.jt.with_user(self.manager).write(vals)

    # ── 2. 整份檢查 ──────────────────────────────────────────────────────
    def test_good_payload_written(self):
        self.assertEqual(self._put(self.jt, usage()), {'ok': True})
        self.env.invalidate_all()
        self.assertEqual({key: self.jt[key] for key in COUNTS}, COUNTS)
        self.assertEqual(self.jt.usage_state, 'ok')
        day = self.env['console.tenant.usage.day'].search([('tenant_id', '=', self.jt.id)])
        self.assertEqual((len(day), day.day, day.active_users), (1, date(2026, 11, 11), 5))

    def test_bad_payloads_rejected_and_old_kept(self):
        self._put(self.jt, usage())
        bad = [
            {k: v for k, v in usage().items() if k != 'photo_count'},          # 少一個鍵
            dict(usage(), extra=1),                                             # 多一個鍵
            usage(window_days=6),
            usage(active_users=-1),
            usage(photo_count=True),                                            # 布林不算整數
            usage(photo_count=1.5),
            usage(login_users=6),                                               # 登入比有在用多
            usage(log_filled=11),                                               # 已填比應填多
            usage(computed_at='昨天'),
            'not a dict',
        ]
        for payload in bad:
            result = self._put(self.jt, payload)
            self.assertFalse(result['ok'], payload)
            self.assertTrue(result['reason'], payload)
        self.env.invalidate_all()
        self.assertEqual(self.jt.active_users, COUNTS['active_users'], '舊數字保留')
        self.assertEqual(self.jt.usage_state, 'failed')
        self.assertTrue(self.jt.usage_failure_reason)

    def test_failure_then_success(self):
        self.jt.with_user(self.puller).record_usage_failure('客戶站還沒換版')
        self.env.invalidate_all()
        self.assertEqual((self.jt.usage_state, self.jt.usage_failure_reason), ('failed', '客戶站還沒換版'))
        row = self._board_row(self.jt)
        self.assertEqual((row['state'], row['has_data'], row['failure_reason']), ('failed', False, '客戶站還沒換版'))
        self._put(self.jt, usage())
        self.env.invalidate_all()
        self.assertEqual(self.jt.usage_state, 'ok', '同一秒內先失敗、後成功＝成功')
        self.assertEqual(self._board_row(self.jt)['failure_reason'], '', '成功之後不再顯示舊的失敗原因')
        self.assertTrue(self.jt.usage_failure_at, '最後一次失敗的時間留著')
        self.jt.with_user(self.puller).record_usage_failure('缺政府辦公日曆')
        self.env.invalidate_all()
        self.assertEqual(self.jt.usage_state, 'failed', '同一秒內先成功、後失敗＝失敗')

    # ── 3. 每天一筆、頁面 ────────────────────────────────────────────────
    def test_one_row_per_day_rerun_overwrites(self):
        self._put(self.jt, usage(day=11, hour=10))
        self._put(self.jt, usage(day=11, hour=11, active_users=7))
        self._put(self.jt, usage(day=11, hour=15, active_users=8))     # UTC 15:30＝台灣 11-11 23:30，同一天
        days = self.env['console.tenant.usage.day'].search([('tenant_id', '=', self.jt.id)])
        self.assertEqual((len(days), days.active_users), (1, 8))
        self._put(self.jt, usage(day=11, hour=16))                     # UTC 16:30＝台灣 11-12 00:30，下一天
        days = self.env['console.tenant.usage.day'].search([('tenant_id', '=', self.jt.id)])
        self.assertEqual(sorted(days.mapped('day')), [date(2026, 11, 11), date(2026, 11, 12)])

    def test_board_compares_with_last_week(self):
        for day, users in ((1, 2), (4, 3), (8, 4), (11, 6)):
            self._put(self.jt, usage(day=day, active_users=users, login_users=1, log_filled=day % 5))
        row = self._board_row(self.jt)
        self.assertEqual(row['previous']['day'], '2026-11-04', '11-11 的上週＝11-04')
        self.assertEqual((row['active_users'], row['previous']['active_users']), (6, 3))
        self.assertEqual(row['log_rate'], 10, '1／10 個工作天')
        self.assertEqual([point['day'] for point in row['trend']],
                         ['2026-11-01', '2026-11-04', '2026-11-08', '2026-11-11'])
        self.assertIsNone(self._board_row(self.th)['previous'] or None, '沒資料的站沒有上週')

    def test_board_previous_slack(self):
        """剛好 7 天前沒量到：往前最多 3 天找；再早就不比。"""
        self._put(self.jt, usage(day=2))
        self._put(self.jt, usage(day=11))
        self.assertEqual(self._board_row(self.jt)['previous']['day'], '2026-11-02')
        Day = self.env['console.tenant.usage.day']
        Day.search([('tenant_id', '=', self.jt.id), ('day', '=', '2026-11-02')]).unlink()
        self._put(self.jt, usage(computed_at='2026-10-31 10:30:00', active_users=1))
        row = self._board_row(self.jt)
        self.assertFalse(row['previous'], '11 天前的不拿來當上週')
        self.assertEqual(row['active_users'], COUNTS['active_users'], '補寫比較舊的一天：現在的數字不往回蓋')

    def test_no_workdays_rate_is_none(self):
        self._put(self.jt, usage(log_workdays=0, log_filled=0))
        self.assertIsNone(self._board_row(self.jt)['log_rate'], '沒有施工中工程：寫「—」，不是 0%')

    def test_viewer_cannot_write_day_rows(self):
        self._put(self.jt, usage())
        day = self.env['console.tenant.usage.day'].search([('tenant_id', '=', self.jt.id)])
        with self.assertRaises(AccessError):
            day.with_user(self.viewer).write({'active_users': 1})
        with self.assertRaises(AccessError):
            self.env['console.tenant.usage.day'].with_user(self.manager).create(
                {'tenant_id': self.jt.id, 'day': date(2026, 11, 1)})

    # ── 4. 每週摘要 ──────────────────────────────────────────────────────
    def _measure(self, day, lights=None, modules=(), hour=10, sites=('jt', 'th', 'golden')):
        lights = lights or {}
        rows = [make_site(HOST, kind='host', sequence=0, db_name='(host)', db_size_mb=1000 + day)]
        light_rows = make_lights(HOST, kind='host')
        for index, name in enumerate(sites, start=1):
            kind = 'template' if name == 'golden' else 'site'
            rows.append(make_site(name, kind=kind, sequence=index, db_size_mb=100))
            light_rows += make_lights(name, kind=kind, **lights.get(name, {}))
        result = self.source.with_user(self.puller).replace_health(make_payload(
            rows, light_rows, modules=list(modules), computed_at=f'2026-11-{day:02d} {hour:02d}:30:00'))
        self.assertTrue(result['ok'], result)

    def _week(self):
        self.env.invalidate_all()
        return self.source.with_user(self.viewer).get_weekly_data(end=WEEK_END)

    def _digest(self):
        self.env.invalidate_all()
        with patch.object(type(self.source), '_console_week', lambda model, end=None: (date(2026, 11, 9), WEEK_END)):
            return self.source.with_user(self.puller).weekly_digest_text()

    def test_weekly_counts(self):
        red = {'web': ('danger', '回 502')}
        yellow = {'cert': ('warning', '還剩 15 天')}
        mod = 'construction_a'
        for day in range(8, 16):                     # 11-08（上週日，比較用）～11-15
            lights = {'jt': red if day in (9, 10) else yellow if day == 11 else {},
                      'th': dict(red, **yellow) if day == 15 else {}}
            version = '18.0.1.1.0' if day >= 12 else '18.0.1.0.0'
            th_version = '18.0.1.1.0' if day >= 14 else '18.0.1.0.0'
            self._measure(day, lights, modules=[make_module(mod, version, (
                ('jt', version), ('th', th_version), ('golden', False)))])
        week = self._week()
        rows = {row['name']: row for row in week['sites']}
        self.assertEqual(list(rows), ['jt', 'th', 'golden'], '照站台順序，主機另外放')
        self.assertEqual((rows['jt']['red_days'], rows['jt']['yellow_days'], rows['jt']['change_days']), (2, 1, 1))
        self.assertEqual((rows['th']['red_days'], rows['th']['yellow_days'], rows['th']['change_days']), (1, 0, 1),
                         '紅黃都有的那天算紅燈那天')
        self.assertEqual(rows['jt']['measured_days'], 7)
        self.assertEqual(week['host']['deploy_days'], 1, '線上程式 11-12 換了一次')
        self.assertEqual(week['host']['growth_text'], '+6 MB', '1009 → 1015')

    def test_weekly_missing_days_and_usage(self):
        self._measure(10, sites=('jt', 'th', 'qy', 'golden'))
        self._measure(14, sites=('jt', 'th', 'qy', 'golden'))
        self._put(self.jt, usage(day=8, active_users=2, login_users=2))
        self._put(self.jt, usage(day=15, active_users=5, log_workdays=0, log_filled=0))
        week = self._week()
        rows = {row['name']: row for row in week['sites']}
        self.assertEqual(rows['jt']['measured_days'], 2)
        self.assertEqual(rows['jt']['usage']['active_users'], 5)
        self.assertEqual(rows['jt']['usage']['previous']['active_users'], 2)
        self.assertIsNone(rows['jt']['usage']['log_rate'])
        self.assertFalse(rows['golden']['usage'])
        self.assertEqual(week['usage_missing'], ['th'], 'th 沒量到使用度；範本庫、沒登錄成租戶的 qy 不列')
        self.assertEqual((rows['qy']['tenant'], rows['th']['tenant']), (False, True))

    def test_digest_text(self):
        self._measure(14, {'jt': {'web': ('danger', '回 502')}})
        self._put(self.jt, usage(day=8, active_users=2, login_users=2))
        self._put(self.jt, usage(day=15))
        result = self._digest()
        self.assertEqual(set(result), {'ok', 'title', 'text'})
        self.assertEqual(result['title'], '小控台每週摘要 11/09～11/15')
        text = result['text']
        self.assertLessEqual(len(text), DIGEST_MAX)
        self.assertIn('jt：紅 1、黃 0（只量到 1 天）', text)
        self.assertIn('jt：有在用 5 人（2）、日誌 80%（80%）、照片 21 張（21）', text)
        self.assertIn('沒量到使用度：th', text)
        self.assertIn('/odoo/action-construction_console.action_console_weekly', text.splitlines()[-1])

    def test_digest_empty_week(self):
        text = self._digest()['text']
        self.assertIn('這一週沒有任何一天的量測紀錄', text)

    def test_digest_cut_to_limit(self):
        """站很多時從後面拿掉、加「其餘看整頁」，連結一定在最後。"""
        lines = [f'站{i:03d}：紅 0、黃 0' + '，很長的說明' * 5 for i in range(200)]
        text = self.env['console.health.source']._console_fit(lines, '整頁：https://example/odoo/x')
        self.assertLessEqual(len(text), DIGEST_MAX)
        self.assertIn('…（其餘看整頁）', text)
        self.assertTrue(text.endswith('整頁：https://example/odoo/x'))

    def test_report_renders(self):
        self._measure(14, {'jt': {'web': ('danger', '回 502')}})
        self._put(self.jt, usage(day=15))
        report = self.env.ref('construction_console.report_console_weekly')
        with patch.object(type(self.source), '_console_week', lambda model, end=None: (date(2026, 11, 9), WEEK_END)):
            html, _kind = report.with_user(self.viewer)._render_qweb_html(report.report_name, self.source.ids)
        html = html.decode()
        self.assertIn('小控台每週摘要 11/09～11/15', html)
        self.assertIn('jt', html)
        self.assertIn('5 人', html)

    def test_weekly_menu_action(self):
        """選單的伺服器動作：打開量測來源（代碼 measure）的報表。"""
        action = self.env['console.health.source'].with_user(self.viewer).action_open_weekly()
        self.assertEqual(action['type'], 'ir.actions.report')
        self.assertEqual(action['report_name'], 'construction_console.report_console_weekly_document')
        measure = self.env['console.health.source'].search([('code', '=', 'measure')])
        self.assertEqual(action['context']['active_ids'], measure.ids)
