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
from unittest.mock import patch

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.construction_company_dashboard.tests.test_access_switch import SwitchTools
from odoo.addons.construction_company_dashboard.tests.test_dashboard_indicators import (
    FOUND_DATE, FROZEN_NOW, PA_ACTUAL_TODAY, SUPERVISOR_ADMIN, TODAY, DashIndicatorCase,
)
from odoo.addons.construction_supervision_base.models import access_features as af

from ..models.project_briefing import (
    BASICS_ROWS, COVER_MIN_WIDTH, DEFECT_RECENT_ROWS, DEFECT_TEXT_LIMIT, EXCERPT_NAME_LIMIT, EXCERPT_ROWS, PHOTO_LIMIT,
)
from ..utils.pptx_fill import BriefingFillError
from .common import (
    break_package, make_second_template, make_stage_template, make_template, read_back, read_slides,
)

OPERATOR_GROUP = 'construction_supervision_base.group_operator'
MANAGER_GROUP = 'construction_supervision_base.group_engineering_manager'    # 工程管理者＝代操作員＋系統管理員
STAFF_GROUP = 'construction_supervision_base.group_company_staff'
CONTRACTOR_MANAGER_GROUP = 'construction_company_dashboard.group_contractor_manager'    # 營造廠主管（受限帳號）
WIZARD = 'construction.briefing.export.wizard'
TEMPLATE = 'construction.briefing.template'
WRITE_OPERATIONS = ('write', 'create', 'unlink')
# 簡報要讀的功能（權限開關表的列）→ 關掉「查」以後錯誤訊息裡要出現的功能名稱
SOURCE_FEATURES = (('b.progress', '進度與排程'), ('b.daily_log', '施工日誌'), ('b.review', '送審管制'),
                   ('b.defect', '缺失改善'),
                   # 0.3.0 加的幾章讀的資料
                   # （契約工項 b.task 的「查」在開關表上是鎖住的、關不掉，所以不在這裡）
                   ('b.test', '檢試驗'), ('b.photo', '照片'), ('b.payment', '估驗計價'), ('b.inspection', '自主檢查'))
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
    def test_reviewed_without_submit_date_counts_as_submitted(self):
        """審查合格但沒補填送審日期的申請也算已送（2026-12-21 改）：核定不可以比已送多。

        修前（只認送審日期）：已送 3、核定 4——開發站工程 500 就是這樣算出「已送 93、核定 97」。"""
        Application = self.env['supervision.review.application']
        Application.create({'project_id': self.pa.id, 'name': 'BRIEF 沒填送審日期', 'expected_review_date': date(2026, 10, 20),
                            'final_review_date': date(2026, 10, 25), 'final_review_result': 'pass'})
        Application.create({'project_id': self.pa.id, 'name': 'BRIEF 只有審查結果', 'expected_review_date': date(2026, 10, 21),
                            'final_review_result': 'fail'})
        Application.create({'project_id': self.pa.id, 'name': 'BRIEF 截止日後才審', 'expected_review_date': date(2026, 10, 22),
                            'final_review_date': AFTER_CUTOFF, 'final_review_result': 'pass'})
        values = self._as(self.manager, self.pa)._briefing_data(TODAY)['values']
        self.assertEqual((values['review.total'], values['review.submitted'], values['review.approved']), ('8', '5', '4'))
        self.assertLessEqual(int(values['review.approved']), int(values['review.submitted']))
        later = self._as(self.manager, self.pa)._briefing_data(AFTER_CUTOFF)['values']
        self.assertEqual((later['review.submitted'], later['review.approved']), ('7', '5'))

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


SECOND_CONTRACT_AMOUNT = 4000.0
RAIN_DAY = date(2026, 11, 3)
PHOTO_BEFORE = ('2026-10-01 02:00:00', '2026-10-10 02:00:00', '2026-10-20 02:00:00')
PHOTO_AFTER = '2026-11-20 02:00:00'


@tagged('post_install', '-at_install', 'construction_briefing')
class TestBriefingSecondEdition(DashIndicatorCase):
    """第二版各章（0.3.0）：每一章的數字對得上系統裡的資料。夾具沿用儀表板的 PA（估驗三期、檢試驗三筆、日誌、照片）。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = cls._user('brief2_manager', [MANAGER_GROUP], cls.co_s)
        cls.template = cls.env['construction.briefing.template'].create({
            'name': 'BRIEF 第二版', 'company_id': cls.co_s.id, 'pptx_filename': 'brief2.pptx',
            'pptx_file': base64.b64encode(make_second_template())})
        cls.pa.write({'contract_amount': SECOND_CONTRACT_AMOUNT})
        # 契約工項第一層：夾具原有「1」（10 × 100＝1,000），再加「2」（3,000）與一筆第二層的（不列）
        Task = cls.env['project.task']
        Task.create({'name': 'BRIEF 第二項', 'project_id': cls.pa.id, 'item_no': '2', 'unit': '式', 'planned_qty': 30.0, 'unit_price': 100.0})
        Task.create({'name': 'BRIEF 孤兒細項', 'project_id': cls.pa.id, 'item_no': '1.3.19', 'unit': '式', 'planned_qty': 1.0, 'unit_price': 50.0})
        # 計畫書：一筆機關核定、一筆只送審、一筆還沒送、一筆截止日後才送；另一類（施工圖）不列
        Plan = cls.env['supervision.plan.control']
        for number, vals in enumerate((
            {'first_submit_date': date(2026, 10, 1), 'authority_approve_date': date(2026, 10, 9)},
            {'first_submit_date': date(2026, 10, 2)}, {}, {'first_submit_date': AFTER_CUTOFF},
        ), 1):
            Plan.create(dict(vals, project_id=cls.pa.id, name='BRIEF 計畫書 %d' % number, item_no=str(number), control_type='plan'))
        Plan.create({'project_id': cls.pa.id, 'name': 'BRIEF 施工圖', 'item_no': '9', 'control_type': 'drawing',
                     'first_submit_date': date(2026, 10, 3)})
        for shot_at in PHOTO_BEFORE + (PHOTO_AFTER,):
            cls._photo(cls.pa, shot_at)

    def _data(self, cutoff=TODAY, wanted=None):
        self.env.invalidate_all()
        return self._as(self.manager, self.pa)._briefing_data(cutoff, wanted=wanted)

    @freeze_time(FROZEN_NOW)
    def test_estimate_is_dashboard_cumulative_over_contract_amount(self):
        cumulative = self.est['oct'].subtotal + self.est['nov3'].subtotal
        self.assertGreater(self.est['nov4'].subtotal, 0, '前提：草稿那期有金額，算進去會不一樣')
        values = self._data()['values']
        self.assertEqual(values['estimate.cumAmount'], '{:,.0f}'.format(cumulative))
        self.assertEqual(values['estimate.count'], '2')
        self.assertEqual(values['estimate.percent'], '%.1f' % (cumulative / SECOND_CONTRACT_AMOUNT * 100))
        self.assertEqual(values['estimate.text'], '累計估驗 %s 元，占契約金額 %s%%（共 2 期）' % (
            values['estimate.cumAmount'], values['estimate.percent']))
        self.assertAlmostEqual(self._as(self.manager, self.pa).dash_estimate_cum_percent, cumulative / SECOND_CONTRACT_AMOUNT * 100,
                               places=2, msg='與工程時程頁「已估驗」同一個數字')
        early = self._data(cutoff=date(2026, 10, 31))['values']
        self.assertEqual(early['estimate.count'], '1', '截止日在 11/03 那期以前：只算 10/15 那期')
        # 契約金額沒填：不寫占比，寫「未填契約金額」
        with patch.object(type(self.env['project.project']), '_dash_amount_percent', return_value=0.0):
            self.pa.sudo().write({'contract_amount_manual': True, 'contract_amount': 0})
        self.env.invalidate_all()
        self.assertFalse(self.pa.contract_amount, '前提：手動輸入 0 寫得進去')
        blank = self._data()['values']
        self.assertEqual(blank['estimate.percent'], '')
        self.assertIn('未填契約金額', blank['estimate.text'])

    @freeze_time(FROZEN_NOW)
    def test_works_table_lists_first_level_items_and_total(self):
        data = self._data()
        rows = data['tables']['works']
        self.assertEqual([(row['no'], row['name'], row['amount'], row['weight']) for row in rows], [
            ('1', 'DASHB 工項', '1,000', '25.0'), ('2', 'BRIEF 第二項', '3,000', '75.0'), ('', '合計', '4,000', '100.0')],
            '只列第一層（項次 1.3.19 那筆不列），最後一列合計')
        self.assertEqual(data['values']['works.total'], '4,000')
        self.env['project.task'].search([('project_id', '=', self.pa.id), ('item_no', '=', '2')]).write({'active': False})
        self.assertEqual([row['name'] for row in self._data()['tables']['works']], ['DASHB 工項', '合計'], '封存的工項不列')

    @freeze_time(FROZEN_NOW)
    def test_works_table_leaves_out_the_grand_total_row(self):
        """標單表尾的「總價(總計)」（匯入時標「不計入契約金額」）不列：列進來合計會變兩倍（2026-12-23 正式站兩個工程都是）。"""
        grand_total = self.env['project.task'].create({
            'name': '總價(總計)', 'project_id': self.pa.id, 'item_no': '參', 'unit': '式', 'planned_qty': 1.0,
            'unit_price': 4000.0, 'exclude_from_contract_amount': True})
        self.assertEqual(grand_total.planned_amount, 4000.0, '前提：這一列有金額，沒排除就會算進去')
        data = self._data()
        self.assertEqual([(row['name'], row['amount'], row['weight']) for row in data['tables']['works']], [
            ('DASHB 工項', '1,000', '25.0'), ('BRIEF 第二項', '3,000', '75.0'), ('合計', '4,000', '100.0')])
        self.assertEqual(data['values']['works.total'], '4,000')

    @freeze_time(FROZEN_NOW)
    def test_main_items_table_lists_quantities_of_the_biggest_leaf_items(self):
        """主要工項數量表：最細工項裡契約金額最大的幾個，照標單順序；單位是「式」的、整包費用、不計入契約金額的不列。"""
        Task = self.env['project.task']
        Task.search([('project_id', '=', self.pa.id)]).write({'active': False})
        for number in range(12):
            Task.create({'name': 'MAIN %02d' % number, 'project_id': self.pa.id, 'item_no': '7.%d' % number, 'unit': 'M2',
                         'sequence': 100 + number, 'planned_qty': 1234.5, 'unit_price': 10.0 + number})
        for name, extra in (('MAIN 整包', {'is_lump_sum': True}), ('MAIN 不計入', {'exclude_from_contract_amount': True}),
                            ('MAIN 一式', {})):
            Task.create(dict({'name': name, 'project_id': self.pa.id, 'item_no': '8', 'unit': '式', 'planned_qty': 1.0,
                              'unit_price': 9999999.0}, **extra))
        rows = self._data()['tables']['main_items']
        self.assertEqual([row['name'] for row in rows], ['MAIN %02d' % number for number in range(2, 12)], '金額最小的兩項不列')
        self.assertEqual(rows[0], {'no': '1', 'name': 'MAIN 02', 'unit': 'M2', 'qty': '1,234.5', 'doneQty': '0', 'doneRate': '0.0'})
        Task.search([('project_id', '=', self.pa.id), ('name', '=', 'MAIN 02')]).name = '長' * 40
        self.assertEqual(self._data()['tables']['main_items'][0]['name'], '長' * 24 + '…', '太長會撐破表格')

    @freeze_time(FROZEN_NOW)
    def test_plan_table_and_counts(self):
        data = self._data()
        self.assertEqual([row['name'] for row in data['tables']['plan']], ['BRIEF 計畫書 %d' % n for n in (1, 2, 3, 4)],
                         '只列計畫書這一類、照項次排')
        self.assertEqual((data['values']['plan.total'], data['values']['plan.submitted'], data['values']['plan.approved']),
                         ('4', '2', '1'))
        self.assertEqual(self._data(cutoff=AFTER_CUTOFF)['values']['plan.submitted'], '3')

    @freeze_time(FROZEN_NOW)
    def test_test_table_groups_by_standard(self):
        standard = self.test_done.standard_id
        data = self._data()
        self.assertEqual([(row['name'], row['items'], row['count'], row['pass'], row['fail'], row['pending']) for row in data['tables']['test']],
                         [(standard.material, '1', '3', '1', '0', '2')])
        self.assertEqual((data['values']['test.total'], data['values']['test.items'], data['values']['test.pass'],
                          data['values']['test.pending']), ('3', '1', '1', '2'))
        # 同一個試驗工項（material）底下再多一個試驗項目：還是一列，試驗項目數變 2。
        # 修前（一個試驗項目一列、名稱用 display_name）：會多出一列名稱一模一樣的（開發站工程 500 的 HDPE 連三列）
        second = standard.copy({'name': 'BRIEF 另一個試驗項目', 'material': standard.material})
        self.test_done.copy({'standard_id': second.id, 'result': 'fail'})
        data = self._data()
        self.assertEqual([(row['name'], row['items'], row['count'], row['pass'], row['fail'], row['pending']) for row in data['tables']['test']],
                         [(standard.material, '2', '4', '1', '1', '2')])
        self.assertEqual((data['values']['test.items'], data['values']['test.standards'], data['values']['test.total']), ('1', '2', '4'))

    @freeze_time(FROZEN_NOW)
    def test_rain_days_come_from_daily_logs(self):
        sheets = self.env['daily.log.sheet'].search([('project_id', '=', self.pa.id), ('log_date', '<=', TODAY)])
        self.assertTrue(sheets, '前提：PA 有施工日誌')
        before = self._data()['values']
        self.assertEqual(before['rain.logDays'], str(len(set(sheets.mapped('log_date')))))
        sheets[0].sudo().write({'weather_am': 'sunny', 'weather_pm': 'heavy_rain'})
        after = self._data()
        self.assertEqual(int(after['values']['rain.total']), int(before['rain.total']) + 1, '下午豪雨：多一個降雨天')
        month = '%d年%d月' % (sheets[0].log_date.year - 1911, sheets[0].log_date.month)
        self.assertIn(month, [row['month'] for row in after['tables']['rain']])
        self.assertEqual(sum(int(row['rainDays']) for row in after['tables']['rain']), int(after['values']['rain.total']))
        self.assertEqual(sum(int(row['logDays']) for row in after['tables']['rain']), int(after['values']['rain.logDays']))

    @freeze_time(FROZEN_NOW)
    def test_inspection_table_is_the_dashboard_statistics(self):
        data = self._data()
        stats = self._as(self.manager, self.env['project.project'])._dash_inspection_stats_rows(self.pa, True, None, TODAY)
        self.assertEqual([(row['type'], row['count']) for row in data['tables']['inspection']],
                         [(row['type_name'], str(row['count'])) for row in stats])
        total = sum(row['count'] for row in stats)
        self.assertEqual(data['values']['inspection.total'], str(total))
        if total:
            self.assertIn('施工自主檢查共%d次' % total, data['values']['inspection.text'])
        # 一筆都沒有：寫一句通順的話，不是「合格率%」
        with patch.object(type(self.env['project.project']), '_dash_inspection_stats_rows', return_value=[]):
            empty = self._data()
        self.assertEqual(empty['tables']['inspection'], [])
        self.assertEqual(empty['values']['inspection.text'], '尚無施工自主檢查紀錄（草稿不計）')
        self.assertEqual(empty['values']['inspection.passRate'], '')

    @freeze_time(FROZEN_NOW)
    def test_progress_curve_is_month_end_points_and_stops_at_cutoff(self):
        curve = self._data()['charts']['progress_curve']
        chart = self._as(self.manager, self.pa).get_progress_chart_data()
        self.assertEqual(curve['categories'], ['115/11'], 'PA 的進度表只有 11 月')
        (planned_name, planned), (actual_name, actual) = curve['series']
        self.assertEqual((planned_name, actual_name), ('預定進度(%)', '實際進度(%)'))
        self.assertEqual(planned, [chart['planned'][-1]], '月底那一點的累計預定')
        self.assertEqual(actual, [PA_ACTUAL_TODAY], '截止日那個月：實際進度是截止日當天的累計（與 {{progress.actual}} 同一個數字）')
        early = self._data(cutoff=date(2026, 10, 31))['charts']['progress_curve']
        self.assertEqual(early['series'][1][1], [None], '截止日在進度表開始以前：實際是空的')

    @freeze_time(FROZEN_NOW)
    def test_photos_until_cutoff_are_picked_and_shrunk(self):
        Photo = self.env['supervision.photo']
        expected = Photo.search_count([('project_id', '=', self.pa.id), ('shot_date', '<=', TODAY)])
        self.assertGreaterEqual(expected, len(PHOTO_BEFORE))
        self.assertGreater(Photo.search_count([('project_id', '=', self.pa.id)]), expected, '前提：有截止日之後才拍的')
        archived = Photo.with_context(active_test=False).search_count(
            [('project_id', '=', self.pa.id), ('shot_date', '<=', TODAY), ('active', '=', False)])
        self.assertGreater(archived, 0, '前提：夾具有一張封存的照片')
        data = self._data()
        photos = data['photos']['construction']
        # 修前：呼叫端的 context 帶 active_test=False（_as 就是）時，封存的那一張也被算進去（13 ≠ 12）
        self.assertEqual(data['values']['photo.total'], str(expected), '封存的照片不算')
        self.assertEqual(len(photos), min(expected, PHOTO_LIMIT))
        self.assertTrue(all(photo['image'].startswith(b'\xff\xd8') for photo in photos), '都縮成 JPEG')
        self.assertEqual([photo['date'] for photo in photos], sorted(photo['date'] for photo in photos), '照拍攝日期由舊到新')
        self.assertEqual(photos[0]['caption'], '', '名稱是檔名（dashb.png）的不當圖說印出來')
        # 打不開的那一張跳過，不擋整份
        with patch('odoo.addons.construction_briefing.models.project_briefing.prepare_image',
                   side_effect=[BriefingFillError('壞圖')] + [(b'\xff\xd8x', 4, 3)] * len(photos)), \
                self.assertLogs('odoo.addons.construction_briefing.models.project_briefing', level='WARNING'):
            partial = self._data()['photos']['construction']
        self.assertEqual(len(partial), len(photos) - 1)
        self.assertEqual([photo['no'] for photo in partial], [str(n) for n in range(1, len(photos))], '編號照實際放進去的順序')

    @freeze_time(FROZEN_NOW)
    def test_company_staff_gets_the_same_photos_as_the_manager(self):
        """公司員工挑得到的照片跟系統管理員一樣多：夾具的照片附件沒有歸屬到哪一筆（res_id 空白），跟舊系統匯入的照片一樣。

        修前：搜尋條件帶 attachment_id.mimetype，非系統管理員搜不到這種附件 → 公司員工的簡報一張照片都沒有（0 ≠ 12）。"""
        staff = self._user('brief2_staff', [STAFF_GROUP], self.co_s)
        attachments = self.env['supervision.photo'].search([('project_id', '=', self.pa.id)]).attachment_id
        self.assertFalse(any(attachments.mapped('res_id')), '前提：照片附件沒有歸屬（res_id 空白）')
        self.assertFalse(self.env['ir.attachment'].with_user(staff).search([('id', 'in', attachments.ids)]),
                         '前提：公司員工直接搜附件搜不到這幾個')
        manager_data = self._data()
        self.env.invalidate_all()
        staff_data = self._as(staff, self.pa)._briefing_data(TODAY)
        self.assertGreater(int(manager_data['values']['photo.total']), 0)
        self.assertEqual(staff_data['values']['photo.total'], manager_data['values']['photo.total'])
        self.assertEqual(len(staff_data['photos']['construction']), len(manager_data['photos']['construction']))

    @freeze_time(FROZEN_NOW)
    def test_only_what_the_template_uses_is_built(self):
        data = self._data(wanted={'charts': ['defect_category'], 'photos': []})
        self.assertNotIn('progress_curve', data['charts'])
        self.assertEqual(data['photos'], {})
        self.assertIn('photo.total', data['values'], '張數是文字代號，照樣給')

    @freeze_time(FROZEN_NOW)
    def test_export_second_template_end_to_end(self):
        """按「產出並下載」：第二版底版每一章都填得進去，表格列數、照片張數與資料相同。"""
        self.env.invalidate_all()
        wizard = self.env['construction.briefing.export.wizard'].with_user(self.manager).create({
            'project_id': self.pa.id, 'template_id': self.template.id, 'date_to': TODAY})
        self.assertFalse(wizard.template_problem, '底版沒有系統不認得的東西')
        wizard.action_export()
        slides = read_slides(base64.b64decode(wizard.with_context(bin_size=False).output_file))
        data = self._data()
        tables = {name: rows for slide in slides for name, rows in slide['tables'].items()}
        for key in ('works', 'plan', 'test', 'rain'):
            self.assertEqual(len(tables['table:' + key]) - 1, len(data['tables'][key]), key)
        self.assertEqual(sum(len(slide['pictures']) for slide in slides), len(data['photos']['construction']))
        self.assertGreater(len(data['photos']['construction']), 0)
        text = slides[0]['texts'][0]
        self.assertIn('估驗 %s' % data['values']['estimate.text'], text)
        self.assertIn('計畫書 4／2／1', text)
        self.assertNotIn('{{', ''.join(t for slide in slides for t in slide['texts']))


LONG_NAME = 'BRIEF 名稱很長的材料' + '甲' * EXCERPT_NAME_LIMIT
LONG_DEFECT = 'BRIEF 很長的缺失說明' + '乙' * DEFECT_TEXT_LIMIT
REVIEW_STATUS_CATEGORIES = ['合格', '條件式通過', '不合格', '審查中', '尚未送審']


@tagged('post_install', '-at_install', 'construction_briefing')
class TestBriefingStageEdition(DashIndicatorCase):
    """上台用的排法（0.4.0；使用者：「我看到的內容看起來不是很好，至少是無法上臺報告」）：
    一個主題一張——大字結論＋圖＋摘錄表；沒有資料的章節不出；封面帶工程照片、只列有填的單位。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = cls._user('brief3_manager', [MANAGER_GROUP], cls.co_s)
        cls.template = cls.env[TEMPLATE].create({
            'name': 'BRIEF 上台版', 'company_id': cls.co_s.id, 'pptx_filename': 'brief3.pptx',
            'pptx_file': base64.b64encode(make_stage_template())})
        Application = cls.env['supervision.review.application']
        # 1、2 合格；3 條件式通過；4 已送還沒審（名稱很長）；5 截止日之後才送；6 還沒送；7 審了不合格、沒填送審日期
        for number, vals in enumerate((
            {'review_date': date(2026, 10, 5), 'final_review_date': date(2026, 10, 8), 'final_review_result': 'pass'},
            {'review_date': date(2026, 10, 6), 'final_review_date': date(2026, 10, 9), 'final_review_result': 'pass'},
            {'review_date': date(2026, 10, 7), 'final_review_date': date(2026, 10, 10), 'final_review_result': 'conditional'},
            {'review_date': date(2026, 10, 12), 'name': LONG_NAME},
            {'review_date': AFTER_CUTOFF}, {}, {'final_review_result': 'fail'},
        ), 1):
            Application.create(dict({'project_id': cls.pa.id, 'name': 'BRIEF 材料 %d' % number,
                                     'expected_review_date': date(2026, 10, number)}, **vals))

    def _data(self, cutoff=TODAY, wanted=None):
        self.env.invalidate_all()
        return self._as(self.manager, self.pa)._briefing_data(cutoff, wanted=wanted)

    @freeze_time(FROZEN_NOW)
    def test_review_status_values_match_the_chart(self):
        data = self._data()
        values = data['values']
        keys = ('passed', 'conditional', 'rejected', 'pending', 'unsent')
        self.assertEqual([int(values['review.%s' % key]) for key in keys], data['charts']['review_status']['series'][0][1])

    @freeze_time(FROZEN_NOW)
    def test_review_status_chart_adds_up_to_total(self):
        data = self._data()
        chart = data['charts']['review_status']
        self.assertEqual(chart['categories'], REVIEW_STATUS_CATEGORIES)
        (_label, counts), = chart['series']
        self.assertEqual(counts, [2, 1, 1, 1, 2])
        values = data['values']
        self.assertEqual(sum(counts), int(values['review.total']), '每一項恰好落在一類')
        self.assertEqual((values['review.total'], values['review.submitted'], values['review.approved'],
                          values['review.pending'], values['review.unsent']), ('7', '5', '3', '1', '2'))
        later = self._data(cutoff=AFTER_CUTOFF)['charts']['review_status']['series'][0][1]
        self.assertEqual(later, [2, 1, 1, 2, 1], '截止日往後移：11-20 才送的那一項從尚未送審變成審查中')

    @freeze_time(FROZEN_NOW)
    def test_review_recent_rows_are_latest_submitted_first(self):
        rows = self._data()['tables']['review_recent']
        self.assertEqual([row['reviewDate'] for row in rows], ['115.10.12', '115.10.07', '115.10.06', '115.10.05'],
                         '只列有送審日期、到截止日為止的，由新到舊（沒填送審日期的第 7 項、截止日後才送的第 5 項不列）')
        self.assertEqual([row['status'] for row in rows], ['審查中', '條件式通過', '合格', '合格'],
                         '用詞跟狀態圖一致')
        self.assertEqual(rows[0]['name'], LONG_NAME[:EXCERPT_NAME_LIMIT] + '…', '名稱太長就截掉')
        self.assertEqual([row['no'] for row in rows], ['1', '2', '3', '4'])
        Application = self.env['supervision.review.application']
        for number in range(EXCERPT_ROWS):
            Application.create({'project_id': self.pa.id, 'name': 'BRIEF 新送的 %d' % number,
                                'expected_review_date': date(2026, 10, 20), 'review_date': date(2026, 10, 20)})
        rows = self._data()['tables']['review_recent']
        self.assertEqual(len(rows), EXCERPT_ROWS, '最多列這麼多項')
        self.assertEqual({row['reviewDate'] for row in rows}, {'115.10.20'})
        self.assertEqual(len(self._data()['tables']['review']), 7 + EXCERPT_ROWS, '完整的管制表不受影響')

    @freeze_time(FROZEN_NOW)
    def test_basics_lists_only_filled_rows(self):
        project = self._as(self.manager, self.pa)
        blank = {token: '' for _label, token, _suffix in BASICS_ROWS}
        filled = dict(blank, **{'project.name': '甲工程', 'project.contractAmount': '4,000', 'briefing.date': '115年11月5日'})
        self.pa.write({'contract_amount_manual': True, 'contract_amount': 4000.0})
        self.assertEqual(project._briefing_basics(filled), [
            {'label': '工程名稱', 'value': '甲工程'}, {'label': '契約金額', 'value': '4,000 元'},
            {'label': '資料截止日', 'value': '115年11月5日'}], '沒填的不列（修前：契約編號、監造單位各留一列空白）')
        rows = self._data()['tables']['basics']
        self.assertEqual(rows[0], {'label': '工程名稱', 'value': self.pa.name})
        self.assertTrue(all(row['value'].strip() for row in rows))
        labels = [row['label'] for row in rows]
        self.assertEqual(labels, [label for label, _token, _suffix in BASICS_ROWS if label in labels], '順序照定義')
        # 沒填契約金額：不印「0 元」
        with patch.object(type(self.env['project.project']), '_dash_amount_percent', return_value=0.0):
            self.pa.sudo().write({'contract_amount_manual': True, 'contract_amount': 0})
        self.env.invalidate_all()
        self.assertFalse(self.pa.contract_amount, '前提：手動輸入 0 寫得進去')
        self.assertNotIn('契約金額', [row['label'] for row in project._briefing_basics(dict(filled, **{'project.contractAmount': '0'}))])

    @freeze_time(FROZEN_NOW)
    def test_cover_parties_list_only_filled_ones_in_order(self):
        self.pa.sudo().write({'authority_name': 'BRIEF 機關', 'management_company_name': False})
        values = self._data()['values']
        parties = [values['cover.party%d' % number] for number in (1, 2, 3, 4)]
        self.assertEqual(parties[0], '主辦機關　BRIEF 機關')
        self.assertFalse([party for party in parties if party.startswith('監造單位')], '沒填的單位不列')
        filled = [party for party in parties if party]
        self.assertEqual(parties, filled + [''] * (4 - len(filled)), '有填的往前排，用不到的格子是空白')
        self.pa.sudo().write({'management_company_name': 'BRIEF 監造'})
        self.assertEqual(self._data()['values']['cover.party2'], '監造單位　BRIEF 監造')

    @freeze_time(FROZEN_NOW)
    def test_cover_columns_stay_symmetric(self):
        """封面單位橫排三欄（0.5.0）：1 個放中間、2 個放左右、3 個全放；用不到的欄是空白。"""
        def columns():
            values = self._data()['values']
            return [(values['cover.role%d' % slot], values['cover.name%d' % slot]) for slot in (1, 2, 3)]

        self.pa.sudo().write({'authority_name': 'BRIEF 機關', 'management_company_name': 'BRIEF 監造'})
        three = columns()
        self.assertEqual(three[:2], [('主辦機關', 'BRIEF 機關'), ('監造單位', 'BRIEF 監造')])
        self.assertEqual(three[2][0], '施工廠商')
        self.assertTrue(three[2][1], '夾具的工程有施工廠商')
        self.pa.sudo().write({'management_company_name': False})
        two = columns()
        self.assertEqual((two[0], two[1]), (('主辦機關', 'BRIEF 機關'), ('', '')), '2 個：放左右，中間那一欄空白')
        self.assertEqual(two[2], three[2])
        self.pa.sudo().write({'authority_name': False})
        self.assertEqual(columns(), [('', ''), three[2], ('', '')], '1 個：放中間')

    def test_top_rows_are_the_most_frequent_ones(self):
        rows = [{'no': str(number), 'name': name, 'count': str(count)}
                for number, (name, count) in enumerate((('甲', 1), ('乙', 5), ('丙', 5), ('丁', 0), ('戊', 9)), 1)]
        Project = self.env['project.project']
        top = Project._briefing_top_rows(rows, limit=3)
        self.assertEqual([(row['no'], row['name']) for row in top], [('1', '戊'), ('2', '乙'), ('3', '丙')],
                         '次數多的在前、同次數維持原順序、項次重編')
        self.assertEqual(rows[0]['no'], '1', '原本的表不被改到')
        self.assertEqual(len(Project._briefing_top_rows(rows)), len(rows), '不到上限就全部列')
        self.assertEqual(Project._briefing_top_rows([]), [])

    @freeze_time(FROZEN_NOW)
    def test_test_chart_and_top_rows_match_the_statistics(self):
        data = self._data()
        values = data['values']
        self.assertEqual(data['charts']['test_result'], {
            'categories': ['合格', '不合格', '待判定'],
            'series': [('次數', [int(values['test.pass']), int(values['test.fail']), int(values['test.pending'])])]})
        self.assertEqual(sum(data['charts']['test_result']['series'][0][1]), int(values['test.total']))
        self.assertGreater(int(values['test.total']), 0, '前提：夾具有檢試驗紀錄')
        self.assertEqual([row['name'] for row in data['tables']['test_top']],
                         [row['name'] for row in sorted(data['tables']['test'], key=lambda row: -int(row['count']))][:EXCERPT_ROWS])

    @freeze_time(FROZEN_NOW)
    def test_rain_chart_is_the_monthly_table(self):
        sheets = self.env['daily.log.sheet'].search([('project_id', '=', self.pa.id), ('log_date', '<=', TODAY)])
        self.assertTrue(sheets, '前提：PA 有施工日誌')
        sheets[0].sudo().write({'weather_am': 'rainy', 'weather_pm': 'sunny'})
        data = self._data()
        chart = data['charts']['rain_monthly']
        (label, counts), = chart['series']
        self.assertEqual(label, '降雨天數')
        self.assertEqual(counts, [int(row['rainDays']) for row in data['tables']['rain']])
        self.assertEqual(len(chart['categories']), len(data['tables']['rain']))
        self.assertEqual(sum(counts), int(data['values']['rain.total']))
        self.assertGreaterEqual(sum(counts), 1)
        first = sheets.sorted('log_date')[0].log_date
        self.assertEqual(chart['categories'][0], '%d/%02d' % (first.year - 1911, first.month))

    @freeze_time(FROZEN_NOW)
    def test_defect_recent_rows(self):
        safety = {'check_type': 'safety_env', 'defect_category': 'safety'}
        self._defect(self.pa, 'notified', deadline=date(2026, 11, 3),
                     extra=dict(safety, found_date=date(2026, 11, 1), notification_date=date(2026, 11, 1)))
        self._defect(self.pa, 'notified', extra={
            'check_type': 'safety_env', 'defect_category': 'environment', 'defect_description': LONG_DEFECT,
            'found_date': date(2026, 11, 2), 'notification_date': date(2026, 11, 2)})
        self._defect(self.pa, 'notified', extra=dict(safety, found_date=AFTER_CUTOFF, notification_date=AFTER_CUTOFF))
        rows = self._data()['tables']['defect_recent']
        self.assertEqual(len(rows), DEFECT_RECENT_ROWS, '夾具原有 6 件＋這裡 2 件，只摘錄最近的幾件')
        self.assertEqual([row['no'] for row in rows], [str(number) for number in range(1, DEFECT_RECENT_ROWS + 1)])
        self.assertEqual([(row['date'], row['category']) for row in rows[:2]], [('115.11.02', '環境'), ('115.11.01', '職安')],
                         '由新到舊；截止日之後才發現的那一件不列')
        self.assertEqual(rows[0]['description'], LONG_DEFECT[:DEFECT_TEXT_LIMIT] + '…')
        self.assertEqual(rows[1]['deadline'], '115.11.03')
        self.assertEqual(rows[1]['improveDate'], '改善中')
        self.assertEqual({row['date'] for row in rows[2:]}, {'115.10.01'})
        self.assertEqual({row['category'] for row in rows[2:]}, {'施工'})
        later = self._data(cutoff=AFTER_CUTOFF)['tables']['defect_recent']
        self.assertEqual(later[0]['date'], '115.11.20')

    def test_photo_caption_is_one_short_line(self):
        Photo = self.env['supervision.photo']
        caption = self.pa._briefing_photo_caption
        self.assertEqual(caption(Photo.new({'description': '改善後說明：\n（改善狀況）已重新固定'})), '改善後說明： （改善…')
        self.assertEqual(caption(Photo.new({'description': '基樁鋼筋籠吊放'})), '基樁鋼筋籠吊放')

    @freeze_time(FROZEN_NOW)
    def test_defect_recent_closed_without_dates_is_not_improving(self):
        defect = self._defect(self.pa, 'notified', extra={
            'found_date': date(2026, 11, 2), 'notification_date': date(2026, 11, 2)})
        self.env.cr.execute('UPDATE %s SET state = %%s, improvement_date = NULL, closure_date = NULL WHERE id = %%s'
                            % defect._table, ('closed', defect.id))
        defect.invalidate_recordset()
        rows = self._data()['tables']['defect_recent']
        self.assertEqual((rows[0]['date'], rows[0]['improveDate']), ('115.11.02', '已結案'))

    def test_cover_image_is_the_middle_one_of_the_wide_landscape_photos(self):
        Project = self.env['project.project']

        def photos(*sizes):
            return [{'image': b'photo %d' % index, 'width': width, 'height': height, 'no': str(index)}
                    for index, (width, height) in enumerate(sizes)]
        self.assertIsNone(Project._briefing_cover_image([]))
        wide = COVER_MIN_WIDTH
        cases = (
            ('夠寬的橫式有三張：挑中間那一張', photos((720, 540), (wide, 900), (wide + 400, 1200), (wide, 675), (900, wide)), 2),
            ('沒有夠寬的：從最寬的橫式裡挑中間', photos((720, 405), (720, 540), (720, 540), (600, 400)), 1),
            ('只有直式：挑最寬的', photos((400, 800), (600, 900)), 1),
            ('只有一張', photos((300, 200)), 0),
        )
        for label, items, expected in cases:
            with self.subTest(label):
                chosen = Project._briefing_cover_image(items)
                self.assertEqual(chosen, {key: items[expected][key] for key in ('image', 'width', 'height')})

    @freeze_time(FROZEN_NOW)
    def test_export_leaves_out_empty_chapters_and_fills_the_rest(self):
        """按「產出並下載」：計畫書一筆都沒有 → 那一張不出；其餘各章填得進去、沒有殘留代號、封面有照片。

        修前（0.3.0）：沒有資料的章節照樣出一張只有「（無資料）」的空表。"""
        for shot_at in PHOTO_BEFORE:
            self._photo(self.pa, shot_at)
        self.assertFalse(self.env['supervision.plan.control'].search([('project_id', '=', self.pa.id)]), '前提：PA 沒有計畫書')
        self.env.invalidate_all()
        wizard = self.env[WIZARD].with_user(self.manager).create({
            'project_id': self.pa.id, 'template_id': self.template.id, 'date_to': TODAY})
        self.assertFalse(wizard.template_problem, '底版沒有系統不認得的東西')
        wizard.action_export()
        slides = read_slides(base64.b64decode(wizard.with_context(bin_size=False).output_file))
        data = self._data()
        names = [name for slide in slides for name in slide['names']]
        self.assertNotIn('table:plan', names, '沒有計畫書：那一張不出')
        tables = {name: rows for slide in slides for name, rows in slide['tables'].items()}
        for key in ('basics', 'review_recent', 'test_top', 'defect_recent'):
            self.assertTrue(data['tables'][key], '前提：%s 有資料' % key)
            self.assertEqual(len(tables['table:' + key]) - 1, len(data['tables'][key]), key)
        if not data['tables']['inspection_top']:
            self.assertNotIn('table:inspection_top', names)
        charts = {name: series for slide in slides for name, series in slide['charts'].items()}
        self.assertEqual(charts['chart:review_status'], {'項數': [2.0, 1.0, 1.0, 1.0, 2.0]})
        self.assertEqual([name for name, *_frame in slides[0]['pictures']], ['圖片 cover'], '封面放了照片')
        self.assertIn('審查中 1／尚未送審 2', [text for slide in slides for text in slide['texts']])
        self.assertNotIn('{{', ''.join(text for slide in slides for text in slide['texts']))
        self.assertNotIn('（無資料）', [cell for rows in tables.values() for row in rows for cell in row])
