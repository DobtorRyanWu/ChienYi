# -*- coding: utf-8 -*-
"""產出查核簡報（精靈 → pptx）：用儀表板測試的夾具工程 PA，把產出的檔讀回來比數字。

鎖住三件事：
1. 簡報上的數字就是系統那一份（工期 4／21 剩 17、進度預定 12 實際 5 落後 7 與儀表板同一份；送審表列數＝申請筆數；
   缺失圓餅＝各類件數）。
2. 工程管理者（系統管理員）、代操作員、公司員工能用（2026-12-21 使用者核可開給後兩種）；底版只有系統管理員改得到。
   其他帳號（只帶工程後台使用者的、一般內部帳號、營造廠主管）叫不到；公司員工又被塞進受限群組的帳號也叫不到。
3. 底版分公司：別家公司的底版選不到、硬塞也不出檔。
4. 資料用按的人自己的權限讀：權限開關表把某個功能的「查」關掉，就不出檔（不出少一章的簡報）。
5. 產出的檔只有按的人自己拿得到，不掛在工程上。
"""
import base64
from datetime import date

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.construction_company_dashboard.tests.test_access_switch import SwitchTools
from odoo.addons.construction_company_dashboard.tests.test_dashboard_indicators import (
    FOUND_DATE, FROZEN_NOW, SUPERVISOR_ADMIN, TODAY, DashIndicatorCase,
)
from odoo.addons.construction_supervision_base.models import access_features as af

from .common import break_package, make_template, read_back

OPERATOR_GROUP = 'construction_supervision_base.group_operator'
MANAGER_GROUP = 'construction_supervision_base.group_engineering_manager'    # 工程管理者＝代操作員＋系統管理員
STAFF_GROUP = 'construction_supervision_base.group_company_staff'
CONTRACTOR_MANAGER_GROUP = 'construction_company_dashboard.group_contractor_manager'    # 營造廠主管（受限帳號）
WIZARD = 'construction.briefing.export.wizard'
TEMPLATE = 'construction.briefing.template'
WRITE_OPERATIONS = ('write', 'create', 'unlink')
# 簡報要讀的功能（權限開關表的列）→ 關掉「查」以後錯誤訊息裡要出現的功能名稱
SOURCE_FEATURES = (('b.progress', '進度與排程'), ('b.daily_log', '施工日誌'), ('b.review', '送審管制'),
                   ('b.defect', '缺失改善'))
ROWS_PER_SLIDE = 3
PPTX_FILL_LOGGER = 'odoo.addons.construction_briefing.utils.pptx_fill'
REVIEW_COUNT = 5
# PA 夾具的缺失都是 workmanship（施工）共 6 筆，這裡再加職安 2、環境 1、截止日之後才發現的職安 1（不算）
EXPECTED_DEFECTS = (['職安', '環境', '施工'], [2.0, 1.0, 6.0])
EXPECTED_DEFECT_TOTAL = 9
EXPECTED_DEFECT_CLOSED = 1
AFTER_CUTOFF = date(2026, 11, 20)


@tagged('post_install', '-at_install', 'construction_briefing')
class TestBriefingExport(DashIndicatorCase, SwitchTools):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.operator = cls._user('brief_operator', [OPERATOR_GROUP], cls.co_s)
        cls.manager = cls._user('brief_manager', [MANAGER_GROUP], cls.co_s)
        # 兩家公司都能切換的工程管理者：看得到別家公司的底版，但拿它產這個工程的簡報要被擋
        cls.multi = cls._user('brief_multi', [MANAGER_GROUP], cls.co_s, cls.co_s | cls.co_a)
        cls.staff = cls._user('brief_staff', [STAFF_GROUP], cls.co_s)
        cls.staff_two = cls._user('brief_staff_two', [STAFF_GROUP], cls.co_s)
        cls.template = cls.env['construction.briefing.template'].create({
            'name': 'BRIEF 底版', 'company_id': cls.co_s.id, 'pptx_filename': 'brief.pptx',
            'pptx_file': base64.b64encode(make_template(three_d=True, body_rows=ROWS_PER_SLIDE))})
        Application = cls.env['supervision.review.application']
        for number in range(1, REVIEW_COUNT + 1):
            Application.create({
                'project_id': cls.pa.id, 'name': 'BRIEF 材料 %d' % number,
                'expected_review_date': date(2026, 10, number),
                # 1、2 已送且合格；3 已送、條件式通過；4 截止日之後才送；5 還沒送
                'review_date': {1: date(2026, 10, 5), 2: date(2026, 10, 6), 3: date(2026, 10, 7),
                                4: AFTER_CUTOFF}.get(number),
                'final_review_date': {1: date(2026, 10, 8), 2: date(2026, 10, 9), 3: date(2026, 10, 10)}.get(number),
                'final_review_result': {1: 'pass', 2: 'pass', 3: 'conditional'}.get(number),
            })
        safety = {'check_type': 'safety_env', 'defect_category': 'safety'}
        cls._defect(cls.pa, 'notified', extra=safety)
        cls._defect(cls.pa, 'notified', extra=safety)
        cls._defect(cls.pa, 'notified', extra={'check_type': 'safety_env', 'defect_category': 'environment'})
        cls._defect(cls.pa, 'notified', extra=dict(safety, found_date=AFTER_CUTOFF, notification_date=AFTER_CUTOFF))

    def _wizard(self, user, project=None, template=None):
        self.env.invalidate_all()
        return self.env['construction.briefing.export.wizard'].with_user(user).create({
            'project_id': (project or self.pa).id, 'template_id': (template or self.template).id, 'date_to': TODAY})

    def _export(self, user, **kwargs):
        """按「產出並下載」。回產出視窗的紀錄（檔在 output_file、檔名在 output_filename）。"""
        wizard = self._wizard(user, **kwargs)
        action = wizard.action_export()
        self.assertEqual(action['type'], 'ir.actions.act_url')
        self.assertIn('model=%s&id=%s&field=output_file' % (WIZARD, wizard.id), action['url'])
        return wizard

    def _content(self, wizard):
        return base64.b64decode(wizard.with_context(bin_size=False).output_file)

    def _project_files(self):
        """掛在工程 PA 上的附件。"""
        return self.env['ir.attachment'].search([('res_model', '=', 'project.project'), ('res_id', '=', self.pa.id)])

    @freeze_time(FROZEN_NOW)
    def test_exported_numbers_are_the_system_numbers(self):
        wizard = self._export(self.manager)
        self.assertTrue(wizard.output_filename.endswith('_20261105.pptx'))
        result = read_back(self._content(wizard))
        # 文字：工程名稱照原樣（夾具的名稱故意放了 <script> 與引號）、截止日民國寫法
        self.assertEqual(result['texts'][0][0], '工程：%s（115年11月5日）' % self.pa.name)
        # 工期、進度：與儀表板同一份（PA：第 4／21 工作天剩 17；預定 12、實際 5、落後 7）
        pa = self._as(self.manager, self.pa)
        self.assertEqual((pa.dash_workday_elapsed, pa.dash_workday_total, pa.dash_workday_remaining), (4, 21, 17))
        self.assertEqual(
            result['texts'][0][1],
            '工期 第 4／21 工作天，剩 17 工作天；進度 預定 %.1f%%　實際 %.1f%%　落後 %.1f%%；缺失 %d 件、已結案 %d 件' % (
                pa.dash_progress_planned, pa.dash_progress_actual, -pa.dash_progress_variance,
                EXPECTED_DEFECT_TOTAL, EXPECTED_DEFECT_CLOSED))
        # 表：5 筆、一張 3 筆 → 兩張；列數＝申請筆數、照預定送審日期排
        body = [row for table in result['tables'] for row in table[1:]]
        self.assertEqual(len(result['tables']), 2)
        self.assertEqual([row[1] for row in body], ['BRIEF 材料 %d' % number for number in range(1, REVIEW_COUNT + 1)])
        self.assertEqual([row[0] for row in body], ['1', '2', '3', '4', '5'])
        self.assertEqual([row[2] for row in body], ['合格', '合格', '條件通過', '', ''])
        self.assertEqual(result['texts'][1][0], '送審表（第 1／2 張）應送 5 項')
        # 圖：缺失依類別；截止日之後才發現的那一筆不算。底版的立體圓餅還是立體圓餅
        self.assertEqual(result['chart'], EXPECTED_DEFECTS)
        self.assertTrue(result['pie3d'])
        self.assertEqual(result['slides'], 4)

    @freeze_time(FROZEN_NOW)
    def test_review_counts_respect_cutoff(self):
        data = self._as(self.manager, self.pa)._briefing_data(TODAY)
        self.assertEqual((data['values']['review.total'], data['values']['review.submitted'],
                          data['values']['review.approved']), ('5', '3', '3'))
        later = self._as(self.manager, self.pa)._briefing_data(AFTER_CUTOFF)
        self.assertEqual(later['values']['review.submitted'], '4', '截止日往後移，11-20 才送的那一筆就算已送')
        self.assertEqual(later['values']['defect.safety'], '3', '截止日往後移，11-20 才發現的職安缺失就算進來')
        self.assertEqual(data['values']['defect.safety'], '2')

    @freeze_time(FROZEN_NOW)
    def test_output_belongs_to_the_one_who_exported(self):
        """產出的檔放在產出視窗自己的紀錄上：不掛在工程上，別人（同公司的公司員工、工程管理者）讀不到那筆紀錄。

        修前（0.1.0）：檔掛在工程上，能看工程的人都拿得到。"""
        before = self._project_files()
        wizard = self._export(self.staff)
        self.assertEqual(self._project_files(), before, '工程上不可以多出附件')
        self.assertTrue(self._content(wizard).startswith(b'PK'), '按的人自己拿得到檔')
        # 欄位附件要在條件裡點名 res_field 才搜得到（核心預設把它們藏起來）
        stored = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', WIZARD), ('res_id', '=', wizard.id), ('res_field', '=', 'output_file')])
        self.assertEqual(stored.mapped('res_field'), ['output_file'], '檔存在產出視窗那筆紀錄的欄位上')
        for other in (self.staff_two, self.manager, self.operator):
            with self.subTest(other.login):
                self.env.invalidate_all()
                self.assertFalse(self.env[WIZARD].with_user(other).search([('id', '=', wizard.id)]))
                with self.assertRaises(AccessError):
                    self.env[WIZARD].with_user(other).browse(wizard.id).read(['output_file'])
                with self.assertRaises(AccessError):
                    stored.with_user(other).read(['datas'])
        # 視窗紀錄被清掉（系統定期清暫存紀錄）時，檔跟著清掉
        wizard.sudo().unlink()
        self.assertFalse(stored.exists())

    @freeze_time(FROZEN_NOW)
    def test_operator_and_company_staff_can_export(self):
        """代操作員、公司員工產得出來，內容跟工程管理者產的一樣；底版只能選來用，不能改。"""
        expected = read_back(self._content(self._export(self.manager)))
        Template = self.env[TEMPLATE]
        for user in (self.operator, self.staff):
            with self.subTest(user.login):
                action = self._as(user, self.pa).action_open_briefing_wizard()
                self.assertEqual(action['res_model'], WIZARD)
                result = read_back(self._content(self._export(user)))
                self.assertEqual(result, expected)
                self.assertEqual(Template.with_user(user).search([('name', 'like', 'BRIEF')]), self.template)
                for operation in WRITE_OPERATIONS:
                    self.assertFalse(Template.with_user(user).has_access(operation), '底版：%s 不開' % operation)
                with self.assertRaises(AccessError):
                    self.template.with_user(user).write({'name': 'BRIEF 改名'})
                with self.assertRaises(AccessError):
                    Template.with_user(user).create({
                        'name': 'BRIEF 自己傳的', 'company_id': self.co_s.id, 'pptx_filename': 'mine.pptx',
                        'pptx_file': base64.b64encode(make_template())})
        self.assertEqual(expected['slides'], 4)

    @freeze_time(FROZEN_NOW)
    def test_other_accounts_cannot_export(self):
        """沒開的帳號：只帶工程後台使用者的內部帳號、一般內部帳號、營造廠主管。"""
        for user in (self.sup, self.plain, self.mgr):
            with self.subTest(user.login):
                self.assertFalse(self.env[TEMPLATE].with_user(user).has_access('read'))
                self.assertFalse(self.env[WIZARD].with_user(user).has_access('create'))
                with self.assertRaises(AccessError):
                    self._wizard(user).action_export()
                with self.assertRaises(AccessError):
                    self._as(user, self.pa).action_open_briefing_wizard()
                with self.assertRaises(AccessError):
                    self._as(user, self.pa)._briefing_data(TODAY)

    @freeze_time(FROZEN_NOW)
    def test_staff_group_on_restricted_account_is_refused(self):
        """公司員工群組被塞到受限帳號上（群組約束擋得住畫面，這裡用 SQL 繞過）：照受限帳號算，叫不到。

        修前（只看群組）：這個帳號過得了伺服器端的檢查。"""
        self._export(self.staff)
        self.env.flush_all()
        self.env.cr.execute('INSERT INTO res_groups_users_rel (gid, uid) VALUES (%s, %s) ON CONFLICT DO NOTHING',
                            [self.env.ref(CONTRACTOR_MANAGER_GROUP).id, self.staff.id])
        self.env.invalidate_all()
        self.env.registry.clear_cache()
        self.addCleanup(self.env.registry.clear_cache)
        self.assertTrue(self.staff.has_group(STAFF_GROUP), '前提：公司員工群組還在')
        self.assertFalse(self.staff._is_company_staff(), '前提：帶了營造廠主管群組就是受限帳號')
        with self.assertRaises(AccessError):
            self._as(self.staff, self.pa).action_open_briefing_wizard()
        with self.assertRaises(AccessError):
            self._as(self.staff, self.pa)._briefing_data(TODAY)
        with self.assertRaises(AccessError):
            self._wizard(self.staff).action_export()

    @freeze_time(FROZEN_NOW)
    def test_switch_table_read_off_means_no_file(self):
        """權限開關表把簡報要讀的功能「查」關掉：這個等級的人產不出來（訊息寫是哪個功能），不出少一章的簡報；開回去就照常。

        修前：「查」不在讀取層擋，被關掉的人照樣產得出來、資料都在裡面。"""
        for feature, label in SOURCE_FEATURES:
            with self.subTest(feature):
                self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature, read=False)
                with self.assertRaises(AccessError) as caught:
                    self._wizard(self.staff).action_export()
                self.assertIn(label, str(caught.exception))
                self.assertTrue(self._content(self._export(self.operator)).startswith(b'PK'), '代操作員那一欄沒關：照常')
                self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature, read=True)
                self.assertTrue(self._content(self._export(self.staff)).startswith(b'PK'), '開回去就產得出來')

    @freeze_time(FROZEN_NOW)
    def test_template_of_another_company_is_not_usable(self):
        other = self.env['construction.briefing.template'].create({
            'name': 'BRIEF 別家底版', 'company_id': self.co_a.id, 'pptx_filename': 'other.pptx',
            'pptx_file': base64.b64encode(make_template())})
        Template = self.env['construction.briefing.template'].with_user(self.manager)
        self.assertEqual(Template.search([('name', 'like', 'BRIEF')]), self.template,
                         '這位工程管理者只在監造 S 公司：看不到營造 A 的底版')
        # 看不到的底版硬塞給精靈：讀它的時候就被記錄規則擋下（AccessError）
        with self.assertRaises(AccessError):
            self._wizard(self.manager, template=other).action_export()
        self.assertIn(other, self.env['construction.briefing.template'].with_user(self.multi).search([]))
        with self.assertRaises(UserError):
            self._wizard(self.multi, template=other).action_export()

    def test_template_upload_is_checked(self):
        Template = self.env['construction.briefing.template']
        with self.assertRaises(ValidationError):
            Template.create({'name': 'BRIEF 壞檔', 'company_id': self.co_s.id, 'pptx_filename': 'bad.pptx',
                             'pptx_file': base64.b64encode(b'not a pptx')})
        with self.assertRaises(ValidationError):
            Template.create({'name': 'BRIEF 舊格式', 'company_id': self.co_s.id, 'pptx_filename': 'old.ppt',
                             'pptx_file': base64.b64encode(make_template())})
        with self.assertRaises(ValidationError), self.assertLogs(PPTX_FILL_LOGGER, 'WARNING'):
            Template.create({'name': 'BRIEF 裡面壞掉', 'company_id': self.co_s.id, 'pptx_filename': 'broken.pptx',
                             'pptx_file': base64.b64encode(
                                 break_package(make_template(), drop='ppt/slides/slide2.xml'))})
        unknown = Template.create({
            'name': 'BRIEF 有不認得的代號', 'company_id': self.co_s.id, 'pptx_filename': 'unknown.pptx',
            'pptx_file': base64.b64encode(make_template(extra_text='{{no.such}}'))})
        self.assertIn('{{no.such}}', unknown.scan_problem)
        self.assertEqual(unknown.slide_count, 3)
        self.assertFalse(self.template.scan_problem, '測試底版用的代號、表、圖系統都認得')
        with freeze_time(FROZEN_NOW), self.assertRaises(UserError):
            self._wizard(self.manager, template=unknown).action_export()

    def test_found_date_constant_is_before_cutoff(self):
        """夾具前提：PA 原本 6 筆缺失的發現日在截止日以前（不然上面的件數對不上不是程式的問題）。"""
        self.assertLess(FOUND_DATE, TODAY)
        self.assertTrue(self.env.ref(SUPERVISOR_ADMIN))
