# -*- coding: utf-8 -*-
"""缺失改善編號前綴比照舊系統（18.0.6.22.0，2026-12-06 使用者決定）。

比較與出處：E:\\work\\任泰第二期系統開發相關資料1121205\\缺失改善編號前綴_新舊限制比較_2026-12-06.md
1. 前綴不限唯一（舊系統也不限）→ 拿掉「缺失編號全庫唯一」（defect_no_unique）；
   同一天同工程同類型的序號照舊不能重複（unique_sequence_per_day）。
2. 前綴拿掉格式限制（10 字上限、只能中英數）——舊系統沒有這兩條。
3. 缺失單「編號資訊」說明框多一條：前綴改了，舊的單怎麼換成新前綴
   （當日序號先改成當天沒用過的數字存檔，再改回原本的數字存檔）。
"""
from datetime import date

import psycopg2

from odoo.tests.common import TransactionCase, tagged
from odoo.tools import mute_logger

FOUND = date(2026, 12, 6)
MODELS = ('general.defect.improvement', 'reservation.defect.improvement')
NOTE_TITLE = '改了編號前綴，舊的單想換成新前綴'


@tagged('post_install', '-at_install', 'construction_quality')
class TestDefectPrefixEagle(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Config = cls.env['defect.improvement.prefix.config']
        cls.projects = {}
        for model, ptype in zip(MODELS, ('general', 'reservation')):
            pair = cls.env['project.project']
            for suffix in ('A', 'B'):
                code = f'PFX-{ptype[:3].upper()}-{suffix}'
                pair |= cls._project(code, ptype)
            cls.projects[model] = pair
            for project in pair:  # 兩個工程用同一組前綴
                cls.Config.create({'project_id': project.id,
                                   'supervision_prefix': 'SAME', 'contractor_prefix': 'SAMEC'})

    @classmethod
    def _project(cls, code, ptype):
        return cls.env['project.project'].with_context(skip_standard_folders=True).create({
            'name': f'{code} 前綴比照舊系統', 'code': code, 'project_type': ptype,
            'company_id': cls.env.company.id})

    def _defect(self, model, project, **kw):
        vals = {'project_id': project.id, 'found_date': FOUND, 'check_type': 'construction',
                'record_type': 'supervision', 'defect_description': '前綴比照舊系統'}
        if model == 'reservation.defect.improvement':
            vals['is_whole_site'] = True
        vals.update(kw)
        return self.env[model].create(vals)

    # --- 2. 前綴格式限制拿掉 ---
    def test_01_long_and_symbol_prefix_allowed(self):
        """超過 10 字、含符號的前綴可以存，編號照前綴原樣產生。"""
        long_prefix = 'ABCDEFGHIJKLMNO'  # 15 字
        odd_prefix = '北區-1(甲)/B 段'
        project = self._project('PFX-LONG', 'general')
        self.Config.create({'project_id': project.id,
                            'supervision_prefix': long_prefix, 'contractor_prefix': odd_prefix})
        sup = self._defect('general.defect.improvement', project)
        con = self._defect('general.defect.improvement', project, record_type='contractor')
        self.env.flush_all()
        self.assertEqual(sup.defect_no, f'{long_prefix}-施1151206_1')
        self.assertEqual(con.record_type, 'contractor', '夾具：要真的建成營造單')
        self.assertEqual(con.defect_no, f'{odd_prefix}-施1151206_1')

    # --- 1. 缺失編號不再全庫唯一 ---
    def test_02_same_prefix_two_projects_same_number(self):
        """兩個工程用同一個前綴、同一天各建第 1 號 → 編號相同，兩筆都存得進去（一般式、預約式）。"""
        for model in MODELS:
            with self.subTest(model=model):
                first, second = (self._defect(model, p) for p in self.projects[model])
                self.env.flush_all()
                self.assertEqual(first.defect_no, 'SAME-施1151206_1')
                self.assertEqual(second.defect_no, first.defect_no)

    def test_03_same_prefix_supervision_and_contractor(self):
        """同一個工程監造、營造前綴填一樣 → 同一天兩邊的第 1 號編號相同，照樣存得進去。"""
        project = self._project('PFX-SAMESIDE', 'general')
        self.Config.create({'project_id': project.id,
                            'supervision_prefix': 'ONE', 'contractor_prefix': 'ONE'})
        sup = self._defect('general.defect.improvement', project)
        con = self._defect('general.defect.improvement', project, record_type='contractor')
        self.env.flush_all()
        self.assertEqual(con.record_type, 'contractor', '夾具：要真的建成營造單')
        self.assertEqual(sup.defect_no, con.defect_no)

    def test_04_sequence_per_day_still_unique(self):
        """同一天同工程同類型同序號照舊擋（保留 unique_sequence_per_day）。"""
        for model in MODELS:
            with self.subTest(model=model):
                project = self.projects[model][0]
                first = self._defect(model, project)
                second = self._defect(model, project)
                self.env.flush_all()
                with self.assertRaises(psycopg2.IntegrityError), mute_logger('odoo.sql_db'), \
                        self.env.cr.savepoint():
                    second.write({'sequence_number': first.sequence_number})
                    self.env.flush_all()
                self.env.invalidate_all()

    def test_05_db_constraints(self):
        """資料庫裡：兩張缺失表的 defect_no_unique 已刪掉，unique_sequence_per_day 還在。"""
        for table in ('general_defect_improvement', 'reservation_defect_improvement'):
            self.env.cr.execute('SELECT conname FROM pg_constraint WHERE conrelid = %s::regclass', (table,))
            names = {row[0] for row in self.env.cr.fetchall()}
            self.assertNotIn(f'{table}_defect_no_unique', names)
            self.assertIn(f'{table}_unique_sequence_per_day', names)
        for model in MODELS:
            constraint_names = [c[0] for c in self.env[model]._sql_constraints]
            self.assertNotIn('defect_no_unique', constraint_names)
            self.assertIn('unique_sequence_per_day', constraint_names)

    # --- 3. 改前綴之後舊單怎麼換：說明框寫的做法要真的有效 ---
    def test_06_change_prefix_then_resequence(self):
        """前綴改了舊單編號不動；序號改成沒用過的數字存檔、再改回來存檔 → 換成新前綴、序號照舊。

        同一天的其他張（2、3 號）全程不動、不遞補（使用者 2026-12-06 問的情境），所以改回 1 不會撞號；
        舊單暫時是 99 時另外新增的一張拿「目前最大＋1」＝100，不是空出來的 1。
        """
        for model in MODELS:
            with self.subTest(model=model):
                project = self._project(f'PFX-CHG-{model[:3].upper()}', 'general' if model.startswith('general') else 'reservation')
                config = self.Config.create({'project_id': project.id,
                                             'supervision_prefix': 'OLD', 'contractor_prefix': 'OLDC'})
                defect = self._defect(model, project)
                others = self._defect(model, project) | self._defect(model, project)  # 同一天另有 2、3 號
                self.env.flush_all()
                self.assertEqual(defect.defect_no, 'OLD-施1151206_1')
                self.assertEqual(others.mapped('sequence_number'), [2, 3], '夾具：另外兩張是 2、3 號')
                config.write({'supervision_prefix': 'NEW'})
                self.env.flush_all()
                self.env.invalidate_all()
                self.assertEqual(defect.defect_no, 'OLD-施1151206_1', '改前綴不會自動改到舊單')
                defect.write({'sequence_number': 99})
                self.env.flush_all()
                self.env.invalidate_all()
                self.assertEqual(others.mapped('sequence_number'), [2, 3], '改成 99 之後別張不遞補')
                self.assertEqual(others.mapped('defect_no'), ['OLD-施1151206_2', 'OLD-施1151206_3'],
                                 '別張的編號也不跟著換')
                newcomer = self._defect(model, project)
                self.env.flush_all()
                self.assertEqual(newcomer.sequence_number, 100, '新增的拿目前最大＋1，不填空出來的 1')
                defect.write({'sequence_number': 1})
                self.env.flush_all()
                self.env.invalidate_all()
                self.assertEqual(defect.defect_no, 'NEW-施1151206_1')
                self.assertEqual(others.mapped('sequence_number'), [2, 3], '改回 1 之後別張照舊')

    # --- 畫面 ---
    def test_07_views(self):
        """前綴設定畫面拿掉兩條格式限制的說明；兩式缺失單「編號資訊」說明框多改前綴的做法。"""
        arch = self.Config.get_views([(False, 'form')])['views']['form']['arch']
        self.assertNotIn('10個字元', arch)
        self.assertNotIn('只能包含中文', arch)
        self.assertIn('每個工程只能有一組前綴設定', arch)
        for model in MODELS:
            with self.subTest(model=model):
                arch = self.env[model].get_views([(False, 'form')])['views']['form']['arch']
                self.assertIn(NOTE_TITLE, arch)
                self.assertIn('改回原本的數字', arch)
