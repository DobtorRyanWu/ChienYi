# -*- coding: utf-8 -*-
"""說明書撰寫時發現的前台問題回歸（2026-11-02）。

全部用「現場人員」群組的真實使用者（非 sudo）驅動真實路由方法／真實模板渲染：
- P1  日誌詳情頁照片：前台帳號沒有 ir.attachment 讀權，詳情頁取附件原本 403。
- P2  檢試驗頁綁工項：前台帳號沒有 project.task 讀權，模板讀 task_id.name 原本 403。
- P2' 本週目標：首頁與日誌清單頁讀排程明細，要真的有值。
- P17 同一天已有日誌再新增：導回新增頁帶提示，不留下半成品、不跳錯誤頁。
"""

from datetime import date, timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.addons.website.tools import MockRequest
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_portal.controllers.portal import ConstructionPortal
from odoo.addons.construction_supervision_base.utils.local_date import local_today
from odoo.addons.construction_portal.tests.dash_fixtures import (
    contractor_project_vals, contractor_user_vals, make_contractor)

FIELD = 'construction_supervision_base.group_portal_user'   # 現場人員
# 台灣週一 01:00＝UTC 週日 17:00：台灣已經是新的一週，容器的 UTC 日期還在上一週
# （2026-11-23 01:00 test_p2c 實際失敗的時間點）
TAIWAN_MONDAY_1AM_UTC = '2026-11-22 17:00:00'
TAIWAN_MONDAY = date(2026, 11, 23)
PNG_B64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='


@tagged('post_install', '-at_install', 'construction_portal')
class TestPortalManualFixes(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ctrl = ConstructionPortal()
        cls.company = cls.env.company
        # 夾具：前台現場人員是營造方帳號（範圍公司＝工程的承攬廠商）
        cls.contractor = make_contractor(cls.env, '說明書修正測試營造')
        cls.project = cls.env['project.project'].create({
            'name': '說明書修正測試工程', 'code': 'MF-1102',
            'state': 'construction', 'company_id': cls.company.id,
            **contractor_project_vals(cls.contractor),
        })
        cls.env['progress.schedule'].create({
            'project_id': cls.project.id,
            'change_date': fields.Date.today(),
        }).write({'state': 'active'})
        cls.worker = cls.env['res.users'].create({
            'name': 'mf_worker', 'login': 'mf_worker',
            'groups_id': [(6, 0, [cls.env.ref(FIELD).id])],
            **contractor_user_vals(cls.contractor),
        })
        cls.env['supervision.project.member'].create({
            'project_id': cls.project.id, 'user_id': cls.worker.id})
        cls.employee = cls.env['hr.employee'].search(
            [('user_id', '=', cls.worker.id)], limit=1)
        if not cls.employee:
            cls.employee = cls.env['hr.employee'].create({
                'name': 'mf_worker_emp', 'company_id': cls.company.id,
                'user_id': cls.worker.id})
        cls.task = cls.env['project.task'].create({
            'name': 'MF 本週目標工項', 'project_id': cls.project.id})

    def _assert_task_unreadable(self):
        """前提：頁面不能靠前台帳號自己的工項讀取權（P1／P2 的 403 就是這樣來的）。

        2026-11-04 起成員讀得到本案工項（project_task_portal_member_rule），所以先把它換成
        「前台一律讀不到工項」，頁面照樣得靠 sudo 才渲染得出來，這組測試的鑑別力不變。"""
        self.env.ref('construction_portal.project_task_portal_member_rule').active = False
        self.env['ir.rule'].create({
            'name': '測試：前台一律讀不到工項',
            'model_id': self.env['ir.model']._get('project.task').id,
            'domain_force': "[(0, '=', 1)]",
            'groups': [(4, self.env.ref('base.group_portal').id)],
            'perm_read': True, 'perm_write': False, 'perm_create': False, 'perm_unlink': False,
        })
        self.env.invalidate_all()
        with self.assertRaises(AccessError, msg='前提：前台帳號沒有 project.task 讀權'):
            self.task.with_user(self.worker).name

    def _sheet(self, days_ago=0):
        return self.env['daily.log.sheet'].create({
            'supervision_project_id': self.project.id,
            'company_id': self.company.id,
            'employee_id': self.employee.id,
            'log_date': fields.Date.today() - timedelta(days=days_ago),
        })

    def _drive(self, user, method, *args, params=None, **kw):
        """用真實使用者（非 sudo）跑路由方法，並把它交給 request.render 的模板與變數
        真的渲染成 HTML（MockRequest 的 render 只回假字串，模板裡的權限錯誤要這樣才看得到）。
        回傳 (values, html)；路由回的是 redirect 時 values 為 None、html 為 Location。"""
        # 建立資料時超級使用者已把值讀進共用快取，不清掉的話前台帳號讀快取會繞過權限檢查而測不出 403
        self.env.flush_all()
        self.env.invalidate_all()
        env = self.env(user=user)
        seen = {}
        with MockRequest(env) as req:
            req.httprequest.files.getlist.return_value = []
            req.params = params or {}
            req.render = lambda tpl, vals=None, **k: seen.update(tpl=tpl, vals=vals) or '<render>'
            res = method(*args, **kw)
            if 'tpl' not in seen:
                return None, res.headers.get('Location', '')
            html = env['ir.ui.view']._render_template(seen['tpl'], dict(seen['vals']))
        return seen['vals'], html.decode() if isinstance(html, bytes) else html

    # P1 ----------------------------------------------------------------
    def test_p1_log_detail_with_photo_renders_for_field_worker(self):
        sheet = self._sheet()
        att = self.env['ir.attachment'].create({
            'name': 'mf.png', 'datas': PNG_B64, 'mimetype': 'image/png',
            # 與 _portal_save_photos 一致：res_model 是 supervision.photo、沒有 res_id
            'public': False, 'res_model': 'supervision.photo'})
        with self.assertRaises(AccessError, msg='前提：前台帳號本來就讀不到這張附件'):
            att.with_user(self.worker).read(['name'])
        self.env['supervision.photo'].create({
            'project_id': self.project.id, 'attachment_id': att.id,
            'daily_log_id': sheet.id})
        vals, html = self._drive(
            self.worker, self.ctrl.portal_construction_daily_log_detail,
            self.project.id, sheet.id)
        self.assertIsNotNone(vals, '應渲染詳情頁而不是被導走：%s' % html)
        self.assertEqual(vals['photos'].ids, [att.id])
        self.assertIn('/construction/img/%s' % att.id, html)

    # P2 ----------------------------------------------------------------
    def test_p2_test_detail_with_task_renders_for_field_worker(self):
        self._assert_task_unreadable()
        Test = self.env['supervision.test.record']
        standard = self.env['supervision.test.standard'].create({
            'name': 'MF 試驗工項', 'material': 'MF 材料', 'project_id': self.project.id})
        rec = Test.create({
            'project_id': self.project.id, 'standard_id': standard.id,
            'task_id': self.task.id})
        vals, html = self._drive(
            self.worker, self.ctrl.portal_construction_test_detail,
            self.project.id, rec.id)
        self.assertIsNotNone(vals, '應渲染詳情頁而不是被導走：%s' % html)
        self.assertIn('MF 本週目標工項', html)

    # P2' ---------------------------------------------------------------
    def _make_schedule(self):
        self._assert_task_unreadable()
        # 「本週」照台灣日期（頁面用 local_today()）；fields.Date.today() 是容器的 UTC 日期，
        # 台灣週一 0～8 點會落在上一週
        today = local_today()
        week_start = today - timedelta(days=today.weekday())
        sched = self.env['construction.weekly.schedule'].create({
            'supervision_project_id': self.project.id,
            'week_start': week_start,
            'week_end': week_start + timedelta(days=6),
        })
        self.env['construction.weekly.schedule.line'].create({
            'schedule_id': sched.id, 'task_id': self.task.id})
        return sched

    def test_p2b_week_target_has_value_on_daily_log_list(self):
        self._make_schedule()
        vals, html = self._drive(
            self.worker, self.ctrl.portal_construction_daily_logs, self.project.id)
        self.assertIsNotNone(vals, html)
        self.assertIn('MF 本週目標工項', vals['week_target'])
        self.assertIn('MF 本週目標工項', html)

    def test_p2c_week_target_has_value_on_project_home(self):
        self._make_schedule()
        vals, html = self._drive(
            self.worker, self.ctrl.portal_construction_project_detail, self.project.id)
        self.assertIsNotNone(vals, html)
        self.assertIn('MF 本週目標工項', vals['week_target'])

    def test_home_daily_task_only_asks_for_todays_log(self):
        """「每日任務」只剩「填寫今日施工日誌」：沒填給入口，填了打勾、入口消失。"""
        def block():
            vals, html = self._drive(self.worker, self.ctrl.portal_construction_project_detail, self.project.id)
            self.assertIsNotNone(vals, html)
            return html.split('<span>每日任務</span>')[1].split('cy-fab-camera')[0]
        before = block()
        self.assertEqual(before.count('class="cy-taskrow"'), 1)
        self.assertIn('填寫今日施工日誌', before)
        self.assertIn('/construction/%s/daily-log/new' % self.project.id, before)
        for gone in ('例行任務', '登入系統', '上傳施工照片', '上傳照片達'):
            self.assertNotIn(gone, before)
        self.env['daily.log.sheet'].create({
            'supervision_project_id': self.project.id, 'log_date': local_today(), 'employee_id': self.employee.id})
        after = block()
        self.assertIn('cy-taskrow-check done', after)
        self.assertNotIn('cy-taskrow-action', after)

    def test_reminder_link_shows_the_coming_week(self):
        """施工排程的提醒前一天就發：點進來要看到即將開始的那一週，平常打開還是本週。"""
        current = self._make_schedule()
        coming = self.env['construction.weekly.schedule'].create({
            'supervision_project_id': self.project.id, 'week_start': current.week_start + timedelta(days=7)})
        self.env['construction.weekly.schedule.line'].create({'schedule_id': coming.id, 'task_id': self.task.id})
        page = self.ctrl.portal_construction_project_detail
        for param, expected in ((str(coming.id), '即將開始：%s' % coming.week_display), (None, current.week_display),
                                (str(current.id), current.week_display), ('亂填', current.week_display), ('0', current.week_display)):
            vals, html = self._drive(self.worker, page, self.project.id, **({'schedule': param} if param else {}))
            self.assertIsNotNone(vals, html)
            self.assertEqual(vals['week_display'], expected, param)
            self.assertIn('id="cy-week"', html)

    @freeze_time(TAIWAN_MONDAY_1AM_UTC)
    def test_p2d_week_target_on_taiwan_monday_before_8am(self):
        """台灣週一 0～8 點：日誌清單、工程首頁的「本週目標」要是台灣這一週的排程，不是 UTC 還停著的上一週。"""
        self.assertEqual((local_today(), fields.Date.today()), (TAIWAN_MONDAY, TAIWAN_MONDAY - timedelta(days=1)),
                         '前提：台灣已經週一、UTC 還在週日')
        sched = self._make_schedule()
        self.assertEqual(sched.week_start, TAIWAN_MONDAY, '排程是台灣這一週的')
        for label, method in (('日誌清單', self.ctrl.portal_construction_daily_logs),
                              ('工程首頁', self.ctrl.portal_construction_project_detail)):
            vals, html = self._drive(self.worker, method, self.project.id)
            self.assertIsNotNone(vals, f'{label}：{html}')
            self.assertIn('MF 本週目標工項', vals['week_target'], label)

    @freeze_time(TAIWAN_MONDAY_1AM_UTC)
    def test_p2e_today_is_taiwan_date_before_8am(self):
        """台灣 0～8 點：前台的 DAY 天數、底部徽章、新增頁的預設日期、沒帶日期就送出的單，
        都要用台灣的今天，不是容器還停在前一天的 UTC 日期（2026-11-25 示範站凌晨 2 點實際看到預設日期是前一天）。"""
        self.assertEqual((local_today(), fields.Date.today()), (TAIWAN_MONDAY, TAIWAN_MONDAY - timedelta(days=1)),
                         '前提：台灣已經週一、UTC 還在週日')
        today_iso = TAIWAN_MONDAY.isoformat()
        # DAY 天數：今天開工就是第 1 天（用 UTC 日期會算成還沒開工的 0）
        self.project.contract_start_date = TAIWAN_MONDAY
        self.assertEqual(self.ctrl._get_project_day_count(self.project), 1)
        # 底部徽章的未填日誌數：這一週到今天只有週一 1 個工作天（用 UTC 日期會數成上一週的 5 天）
        self.env.flush_all()
        self.env.invalidate_all()
        with MockRequest(self.env(user=self.worker)):
            badges = self.ctrl._get_nav_badges(self.project)
        self.assertEqual(badges['log'], 1)
        # 三個新增頁的預設日期
        for label, method in (('新增日誌', self.ctrl.portal_construction_daily_log_new),
                              ('新增缺失', self.ctrl.portal_construction_defect_new),
                              ('新增自主檢查', self.ctrl.portal_construction_inspection_new)):
            vals, html = self._drive(self.worker, method, self.project.id)
            self.assertIsNotNone(vals, f'{label}：{html}')
            self.assertEqual(vals['today'], today_iso, label)
        # 沒帶日期就送出：日誌存成台灣的今天
        vals, location = self._drive(
            self.worker, self.ctrl.portal_construction_daily_log_create, project_id=str(self.project.id))
        self.assertIsNone(vals)
        logs = self.env['daily.log.sheet'].search([('supervision_project_id', '=', self.project.id)])
        self.assertEqual(logs.mapped('log_date'), [TAIWAN_MONDAY], location)

    # P17 ---------------------------------------------------------------
    def test_p17_duplicate_day_redirects_back_with_error(self):
        self._sheet()
        before = self.env['daily.log.sheet'].search_count(
            [('supervision_project_id', '=', self.project.id)])
        vals, location = self._drive(
            self.worker, self.ctrl.portal_construction_daily_log_create,
            project_id=str(self.project.id),
            log_date=fields.Date.today().isoformat())
        self.assertIsNone(vals)
        self.assertIn('/daily-log/new?error=duplicate_log', location)
        # 新增頁真的把提示畫出來
        vals, html = self._drive(
            self.worker, self.ctrl.portal_construction_daily_log_new,
            self.project.id, params={'error': 'duplicate_log'}, error='duplicate_log')
        self.assertIsNotNone(vals, html)
        self.assertIn('同一天已經有施工日誌', html)
        after = self.env['daily.log.sheet'].search_count(
            [('supervision_project_id', '=', self.project.id)])
        self.assertEqual(before, after, '重複的那筆不可留下')
