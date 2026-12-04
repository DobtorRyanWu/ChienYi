# -*- coding: utf-8 -*-
"""契約金額新規則（2026-12-02 使用者定案 R1～R7，contract_change 18.0.2.9.0、supervision_base 6.15.0）。

R2 還沒套用過變更單：契約金額手動填寫優先，沒手填＝工項合計。
R3 原始契約金額不另外填：沒套用過變更單時＝契約金額；套用第一張時記下套用前的契約金額，之後固定。
R4 有已套用變更單之後：契約金額＝前一次的契約金額＋本次變更金額；不能再手改。
R5 本次變更金額：一般式＝工項增減（＋發包工程費調整）；預約式＝只算發包工程費調整。
R6 變更前＝套用前的契約金額；變更後＝變更前＋本次。

這些測試在 2.8.0／6.14.4 的程式上會失敗（除了標「防退化」的）。
"""

import importlib.util
import os
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, tagged

MIGRATION = os.path.join(os.path.dirname(__file__), '..', 'migrations',
                         '18.0.2.9.0', 'end-migrate.py')
PROJECT_FORM = 'construction_supervision_base.view_supervision_project_form'


@tagged('post_install', '-at_install', 'construction_contract_change')
class TestContractAmountRules(TransactionCase):

    # ── 共用 ────────────────────────────────────────────────────────
    def _project(self, code, project_type, base, state='construction'):
        project = self.env['project.project'].create({
            'name': '契約金額規則 ' + code, 'code': code, 'project_type': project_type,
            'state': state, 'company_id': self.env.company.id})
        Task = self.env['project.task']
        top = Task.create({'name': '發包工程費', 'project_id': project.id, 'item_no': '壹'})
        leaf = Task.create({'name': '工項A', 'project_id': project.id, 'item_no': '一',
                            'parent_id': top.id, 'planned_qty': 1.0, 'unit_price': base,
                            'unit': '式'})
        return project, top, leaf

    def _order(self, project, date, **vals):
        vals.update({'project_id': project.id, 'change_date': date,
                     'change_reason': 'other', 'other_reason_detail': '測試'})
        return self.env['contract.change.order'].create(vals)

    @staticmethod
    def _drive(order):
        order.action_submit()
        order.action_review()
        order.action_approve()
        order.action_apply()

    def _state(self, project):
        self.env.flush_all()
        project.invalidate_recordset()
        return (round(project.contract_amount, 2), round(project.original_contract_amount, 2))

    def _chain(self, project):
        self.env.flush_all()
        self.env.invalidate_all()
        orders = project.change_order_ids.sorted(lambda o: (o.change_no, o.id))
        return [(round(o.original_contract_amount, 2), round(o.change_amount, 2),
                 round(o.new_contract_amount, 2)) for o in orders]

    def _wizard_order(self, project, leaf, date, new_qty=None, lump=0.0, add_top=None):
        order = self._order(project, date)
        wiz = self.env['contract.change.wizard'].create(
            {'change_order_id': order.id, 'project_id': project.id})
        wiz._onchange_project_id()
        if new_qty is not None:
            wl = wiz.wizard_line_ids.filtered(lambda l: l.task_id == leaf)
            wl.change_type = 'modify'
            wl.new_qty = new_qty
        if lump:
            wiz.lump_adjust_amount = lump
        if add_top:
            wiz.write({'wizard_line_ids': [Command.create(dict(add_top, change_type='add',
                                                               parent_kind='top_level'))]})
        wiz.action_confirm()
        self._drive(order)
        return order

    # ── ①預約式：只算發包工程費調整 ─────────────────────────────────────
    def test_1_reservation_counts_only_lump(self):
        """預約式只調上限 +500,000，同一張又新增一個計入的項目、又把既有項目的單價改高 →
        契約金額只加 500,000（R5）；變更單 14,920,000 → 15,420,000。"""
        project, top, leaf = self._project('CA-1', 'reservation', 14920000.0)
        order = self._order(project, '2024-01-01', lump_adjust_amount=500000.0, line_ids=[
            Command.create({'change_type': 'add', 'item_name': '新單價項目', 'item_no': '二',
                            'unit': '式', 'parent_task_id': top.id, 'new_qty': 1.0,
                            'new_unit_price': 70000.0}),
            Command.create({'change_type': 'modify', 'task_id': leaf.id, 'item_name': leaf.name,
                            'unit': leaf.unit, 'parent_task_id': top.id,
                            'original_qty': 1.0, 'original_unit_price': 14920000.0,
                            'new_qty': 1.0, 'new_unit_price': 15000000.0}),
        ])
        self._drive(order)
        self.assertEqual(self._state(project), (15420000.0, 14920000.0))
        self.assertEqual(self._chain(project), [(14920000.0, 500000.0, 15420000.0)])
        # 工項合計已經變了（多了新項目、單價改高），契約金額不跟著它
        self.assertNotAlmostEqual(sum(project._contract_top_tasks().mapped('planned_amount')),
                                  15420000.0, places=0)
        self.assertAlmostEqual(project.total_change_amount, 500000.0, places=2)

    # ── ②原始契約金額：套用第一張之前跟著、套用時固定 ───────────────────
    def test_2_original_follows_until_first_apply(self):
        project, top, leaf = self._project('CA-2', 'general', 1000000.0)
        self.assertEqual(self._state(project), (1000000.0, 1000000.0))
        project.write({'contract_amount': 1200000.0})                    # 手填
        self.assertEqual(self._state(project), (1200000.0, 1200000.0))
        self.assertTrue(project.contract_amount_manual)
        project.write({'contract_amount_manual': False})                 # 取消手填
        self.assertEqual(self._state(project), (1000000.0, 1000000.0))
        leaf.planned_qty = 1.5                                           # 工項變
        self.assertEqual(self._state(project), (1500000.0, 1500000.0))
        # 有變更單、還沒套用：照樣跟著
        draft = self._order(project, '2024-01-01', lump_adjust_amount=100000.0)
        leaf.planned_qty = 2.0
        self.assertEqual(self._state(project), (2000000.0, 2000000.0))
        self.assertEqual(self._chain(project), [(2000000.0, 100000.0, 2100000.0)])
        # 別的程式直接寫原始契約金額 → 改回＝契約金額（R3：不另外填）
        project.write({'original_contract_amount': 777.0})
        self.assertEqual(self._state(project), (2000000.0, 2000000.0))
        # 套用 → 固定在套用前的 2,000,000
        self._drive(draft)
        self.assertEqual(self._state(project), (2100000.0, 2000000.0))
        # 之後工項再變：契約金額、原始都不動（R7）
        leaf.planned_qty = 3.0
        self.assertEqual(self._state(project), (2100000.0, 2000000.0))
        self.assertEqual(self._chain(project), [(2000000.0, 100000.0, 2100000.0)])

    def test_2b_wizard_apply_freezes_amount_before_task_change(self):
        """一般式用精靈改工項：套用過程中工項先變，原始契約金額還是記套用前的。"""
        project, top, leaf = self._project('CA-2B', 'general', 10000000.0)
        project.write({'contract_amount': 10500000.0})                    # 訂約總價≠工項合計
        self._wizard_order(project, leaf, '2024-01-01', new_qty=1.1)      # +1,000,000
        self.assertEqual(self._state(project), (11500000.0, 10500000.0))
        self.assertEqual(self._chain(project), [(10500000.0, 1000000.0, 11500000.0)])

    def test_2c_apply_freezes_even_if_amount_read_mid_apply(self):
        """套用過程中別的模組讀了工程的契約金額（工項已經變、單還沒標已套用）：
        原始契約金額照樣是套用前的，不是那一刻的工項合計。"""
        project, top, leaf = self._project('CA-2C', 'general', 10000000.0)
        Order = type(self.env['contract.change.order'])
        original_update = Order._update_project_contract

        def reading_update(order_self):
            original_update(order_self)
            order_self.project_id.contract_amount        # 觸發重算（例：估驗、進度模組讀契約金額）
            order_self.env.flush_all()

        with patch.object(Order, '_update_project_contract', reading_update):
            self._wizard_order(project, leaf, '2024-01-01', new_qty=1.1)
        self.assertEqual(self._state(project), (11000000.0, 10000000.0))
        self.assertEqual(self._chain(project), [(10000000.0, 1000000.0, 11000000.0)])

    # ── ③112-07：契約金額填訂約總價 → 兩張變更 ────────────────────────────
    def test_3_case_112_07(self):
        project, top, leaf = self._project('CA-3', 'reservation', 14920000.0)
        project.write({'contract_amount': 14926035.0})
        self.assertTrue(project.contract_amount_manual)
        self.assertEqual(self._state(project), (14926035.0, 14926035.0))
        o1 = self._order(project, '2023-10-06', line_ids=[Command.create({
            'change_type': 'add', 'item_name': '試驗A', 'item_no': '1', 'unit': '組',
            'parent_task_id': top.id, 'new_qty': 1.0, 'new_unit_price': 800.0,
            'exclude_from_contract_amount': True})])
        self._drive(o1)
        self.assertEqual(self._state(project), (14926035.0, 14926035.0))
        o2 = self._order(project, '2023-10-26', lump_adjust_amount=3500000.0)
        self._drive(o2)
        self.assertEqual(self._state(project), (18426035.0, 14926035.0))
        self.assertEqual(self._chain(project), [(14926035.0, 0.0, 14926035.0),
                                                (14926035.0, 3500000.0, 18426035.0)])
        self.assertAlmostEqual(project.total_change_amount, 3500000.0, places=2)
        self.assertAlmostEqual(project.change_rate, 3500000.0 / 14926035.0, places=4)
        self.assertAlmostEqual(o2.cumulative_change_amount, 3500000.0, places=2)

    # ── ④變更編號跟日期順序不同（112-06 情形）──────────────────────────
    def test_4_sequence_follows_change_no_not_date(self):
        """第 1 次變更日期比第 2 次晚：先後照變更編號（建立先後）接，不照日期。"""
        project, top, leaf = self._project('CA-4', 'reservation', 8500000.0)
        self._drive(self._order(project, '2023-12-01', lump_adjust_amount=4250000.0,
                                is_limit_exempt=True, exempt_reason='測試：依其他法源'))
        self._drive(self._order(project, '2023-06-01', lump_adjust_amount=2000000.0))
        self._drive(self._order(project, '2023-03-01', lump_adjust_amount=2530000.0))
        self.assertEqual(self._chain(project), [(8500000.0, 4250000.0, 12750000.0),
                                                (12750000.0, 2000000.0, 14750000.0),
                                                (14750000.0, 2530000.0, 17280000.0)])
        self.assertEqual(self._state(project), (17280000.0, 8500000.0))
        # 之後再建一張草稿：變更前＝工程現在的契約金額（不是原始契約金額）
        self._order(project, '2024-01-01', lump_adjust_amount=100000.0)
        self.assertEqual(self._chain(project)[-1], (17280000.0, 100000.0, 17380000.0))

    # ── ⑤有已套用變更單之後改不了契約金額 ──────────────────────────────
    def test_5_locked_after_apply(self):
        project, top, leaf = self._project('CA-5', 'general', 1000000.0)
        self._drive(self._order(project, '2024-01-01', lump_adjust_amount=100000.0))
        self.assertEqual(self._state(project), (1100000.0, 1000000.0))
        with self.assertRaises(UserError):
            project.write({'contract_amount': 1500000.0})
        with self.assertRaises(UserError):
            project.write({'contract_amount_manual': True})
        # 原樣送回來（沒改）不擋
        project.write({'contract_amount': 1100000.0, 'name': project.name + '（改名）'})
        self.assertEqual(self._state(project), (1100000.0, 1000000.0))
        self.assertTrue(project.contract_amount_locked)
        # 表單上兩格唯讀
        with Form(project, view=PROJECT_FORM) as form:
            self.assertTrue(form._get_modifier('contract_amount', 'readonly'))
            self.assertTrue(form._get_modifier('contract_amount_manual', 'readonly'))
            self.assertTrue(form._get_modifier('original_contract_amount', 'readonly'))

    def test_5b_not_locked_before_apply(self):
        """還沒套用過變更單（有草稿也一樣）照樣可以手改（PJ-10），原始契約金額跟著（R3）。"""
        project, top, leaf = self._project('CA-5B', 'general', 1000000.0)
        self._order(project, '2024-01-01', lump_adjust_amount=100000.0)
        project.write({'contract_amount': 1500000.0})
        self.assertEqual(self._state(project), (1500000.0, 1500000.0))
        self.assertFalse(project.contract_amount_locked)

    # ── 一般式防退化：本次變更金額跟以前一樣 ──────────────────────────
    def test_general_change_amount_unchanged(self):
        """一般式：精靈改工項 +1,000,000、再只調上限 +2,000,000 → 跟 2.8.0 算出來的一樣。"""
        project, top, leaf = self._project('CA-G', 'general', 10000000.0)
        self._wizard_order(project, leaf, '2024-01-01', new_qty=1.1)
        self._wizard_order(project, leaf, '2024-02-01', lump=2000000.0)
        self.assertEqual(self._chain(project), [(10000000.0, 1000000.0, 11000000.0),
                                                (11000000.0, 2000000.0, 13000000.0)])
        self.assertEqual(self._state(project), (13000000.0, 10000000.0))

    # ── 精靈：新增頂層項次的說明 ─────────────────────────────────────
    def test_wizard_top_level_add_reservation_needs_no_confirm(self):
        project, top, leaf = self._project('CA-W', 'reservation', 1000000.0)
        order = self._order(project, '2024-01-01')
        wiz = self.env['contract.change.wizard'].create(
            {'change_order_id': order.id, 'project_id': project.id})
        wiz._onchange_project_id()
        wiz.write({'wizard_line_ids': [Command.create({
            'change_type': 'add', 'parent_kind': 'top_level', 'item_no': '貳',
            'item_name': '新頂層', 'unit': '式', 'new_qty': 1.0, 'new_unit_price': 5000.0})]})
        self.assertFalse(wiz.has_top_level_add)
        self.assertIn('預約式工項不影響契約金額', wiz.top_level_add_info or '')

    # ── ⑥migration ──────────────────────────────────────────────────
    def _load_migration(self):
        self.assertTrue(os.path.exists(MIGRATION), '找不到 migrations/18.0.2.9.0/end-migrate.py')
        spec = importlib.util.spec_from_file_location('contract_amount_post_migrate_290', MIGRATION)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_6_migration(self):
        Order = self.env['contract.change.order']
        # a. 沒有變更單、原始≠契約金額（舊匯入寫的訂約總價）→ 原始＝契約金額
        pa, _t, _l = self._project('CA-6A', 'reservation', 14019487.28)
        # b. 預約式三張只調上限、沒有明細（111-09 情形）→ 原始＝現在契約金額－本次合計
        pb, _t, _l = self._project('CA-6B', 'reservation', 8500000.0)
        for i, lump in enumerate((3870000.0, 210000.0, 4000000.0)):
            extra = {'is_limit_exempt': True, 'exempt_reason': '測試'} if i == 0 else {}
            self._drive(self._order(pb, '2022-0%s-01' % (i + 1), lump_adjust_amount=lump, **extra))
        # c. 預約式、匯入工具補的頂層彙總列沒含調整（111-17 情形）→ M3 補上
        pc, tc, _l = self._project('CA-6C', 'reservation', 14193302.0)
        oc = self._order(pc, '2022-05-01', lump_adjust_amount=3000000.0)
        self._drive(oc)
        # d. 手動輸入又有已套用變更單 → 不改原始契約金額
        pd, _t, _l = self._project('CA-6D', 'general', 1000000.0)
        self._drive(self._order(pd, '2024-01-01', lump_adjust_amount=100000.0))
        # e. 111-10 情形：原始契約金額是匯入寫的訂約總價（≠工項合計），第一張的頂層彙總列原金額是工項合計
        #    → 通用規則改成工項合計（訂約總價要靠逐案資料修正寫回）
        pe, _t, _l = self._project('CA-6E', 'reservation', 14920000.0)
        self._drive(self._order(pe, '2022-10-27', lump_adjust_amount=3000000.0))
        # 估驗計價單（存著的 related）
        estimate = None
        if 'payment.estimate' in self.env:
            estimate = self.env['payment.estimate'].create({
                'project_id': pb.id, 'estimate_date': '2022-12-31'})
        self.env.flush_all()

        # 弄成升級前資料庫裡的樣子
        cr = self.env.cr
        cr.execute('UPDATE project_project SET original_contract_amount = 14391482 WHERE id = %s', [pa.id])
        cr.execute('UPDATE project_project SET original_contract_amount = 1, contract_amount = 16580000, '
                   'contract_amount_adjustment = 8080000 WHERE id = %s', [pb.id])
        cr.execute('UPDATE contract_change_order SET original_contract_amount = 0, change_amount = 0, '
                   'new_contract_amount = 0 WHERE project_id = %s', [pb.id])
        # 2.5.0 以前套用的只調上限單沒有任何明細（套用時補頂層彙總列是 2.5.0 才有的）
        cr.execute('DELETE FROM contract_change_order_line WHERE change_order_id IN '
                   '(SELECT id FROM contract_change_order WHERE project_id = %s)', [pb.id])
        # c：頂層彙總列改成不含調整（新＝原），工程契約金額照舊值
        top_line = oc.line_ids.filtered(lambda l: l.is_summary_line and l.item_level == 0)
        self.assertEqual(len(top_line), 1)
        cr.execute('UPDATE contract_change_order_line SET new_unit_price = original_unit_price, '
                   'new_amount = original_amount WHERE id = %s', [top_line.id])
        cr.execute('UPDATE project_project SET original_contract_amount = 14193302, '
                   'contract_amount = 17193302 WHERE id = %s', [pc.id])
        cr.execute('UPDATE project_project SET original_contract_amount = 999, contract_amount = 1234567, '
                   'contract_amount_manual = TRUE WHERE id = %s', [pd.id])
        cr.execute('UPDATE project_project SET original_contract_amount = 14926035, contract_amount = 17920000 '
                   'WHERE id = %s', [pe.id])
        if estimate:
            cr.execute('UPDATE payment_estimate SET contract_amount = 1 WHERE id = %s', [estimate.id])
        self.env.invalidate_all()

        report = self._load_migration().run(self.env)
        self.env.invalidate_all()

        # 金額欄位照工程的幣別進位：新台幣（正式站、rounding 1）存成 14,019,487，美元存 14,019,487.28
        expect_a = pa.currency_id.round(14019487.28)
        self.assertEqual(self._state(pa), (expect_a, expect_a))
        self.assertAlmostEqual(pa.total_change_amount, 0.0, places=2)
        self.assertEqual(self._state(pb), (16580000.0, 8500000.0))
        self.assertEqual(self._chain(pb), [(8500000.0, 3870000.0, 12370000.0),
                                           (12370000.0, 210000.0, 12580000.0),
                                           (12580000.0, 4000000.0, 16580000.0)])
        self.assertEqual(self._state(pc), (17193302.0, 14193302.0))
        self.assertEqual(self._chain(pc), [(14193302.0, 3000000.0, 17193302.0)])
        self.assertAlmostEqual(top_line.new_amount - top_line.original_amount, 3000000.0, places=2,
                               msg='M3：頂層彙總列要補上發包工程費調整')
        self.assertIn(oc.id, [r[0] for r in report['m3_fixed']])
        # d：原始契約金額不改、列出
        self.assertAlmostEqual(pd.original_contract_amount, 999.0, places=2)
        self.assertIn(pd.id, [r[0] for r in report['manual_locked']])
        if estimate:
            self.assertAlmostEqual(estimate.contract_amount, 16580000.0, places=2,
                                   msg='估驗計價單存著的契約金額要跟著工程（走 ORM）')
        # e：原始契約金額改成第一張的頂層彙總明細原金額（工項合計），並列出
        self.assertEqual(self._state(pe), (17920000.0, 14920000.0))
        # 原始契約金額有改的逐筆列出
        changed = {r[0] for r in report['original_changed']}
        self.assertIn(pb.id, changed)
        self.assertIn(pe.id, changed)
        # 跑第二次不再改任何東西
        report2 = self._load_migration().run(self.env)
        self.assertEqual(report2['original_changed'], [])
        self.assertEqual(report2['m3_fixed'], [])
