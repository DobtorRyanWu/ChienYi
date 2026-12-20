# -*- coding: utf-8 -*-
"""到期狀況（即將逾期／已逾期／之後）與逾期罰款（1.10.0；1209 會議老闆交辦）。

修改前這些欄位都不存在、清單只照截止日排：每一支在 1.9.0 上都會失敗。
"""
from datetime import date, timedelta

from freezegun import freeze_time
from lxml import etree

from odoo.exceptions import AccessError
from odoo.tests import Form, new_test_user, tagged
from odoo.tests.common import TransactionCase

from ..models.mail_activity import DUE_LATER, DUE_OVERDUE, DUE_SOON, DUE_SOON_DAYS, due_state

TAIPEI = 'Asia/Taipei'
# 測試用的「今天」：2026-11-18（週三）台灣時間上午 10 點＝UTC 02:00
TODAY = date(2026, 11, 18)
NOW_UTC = '2026-11-18 02:00:00'
# 台灣時間 11-19 凌晨 01:30，UTC 還在 11-18：負責人那邊已經換日了
AFTER_MIDNIGHT_TAIPEI_UTC = '2026-11-18 17:30:00'
DAILY_BIG = 15000.0     # 老闆舉的例子：一天罰一萬五
DAILY_SMALL = 1000.0    # 一天罰一千
LIST_VIEW_XMLID = 'qy_todo.view_qy_todo_activity_list_mine'


@tagged('post_install', '-at_install', 'qy_todo')
class TestQyTodoDuePenalty(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login='qy_due_a', groups='base.group_user,project.group_project_user',
                                 tz=TAIPEI)
        cls.Activity = cls.env['mail.activity']

    def _todo(self, deadline, **extra):
        vals = {'summary': '送審文件', 'user_id': self.user.id, 'date_deadline': deadline}
        vals.update(extra)
        return self.Activity.with_user(self.user)._qy_todo_create_standalone(vals)

    def _fixed(self, deadline, daily, **extra):
        return self._todo(deadline, qy_penalty_basis='fixed', qy_penalty_daily=daily, **extra)

    # ------------------------------------------------------------------
    # 分區
    # ------------------------------------------------------------------
    def test_due_state_boundaries(self):
        """今天到期還算即將逾期；第 7 天還在、第 8 天就是之後；昨天到期是逾期 1 天"""
        self.assertEqual(due_state(TODAY, TODAY), (DUE_SOON, 0))
        self.assertEqual(due_state(TODAY + timedelta(days=DUE_SOON_DAYS), TODAY), (DUE_SOON, 0))
        self.assertEqual(due_state(TODAY + timedelta(days=DUE_SOON_DAYS + 1), TODAY), (DUE_LATER, 0))
        self.assertEqual(due_state(TODAY - timedelta(days=1), TODAY), (DUE_OVERDUE, 1))

    @freeze_time(NOW_UTC)
    def test_bucket_stored_on_create_and_deadline_change(self):
        todo = self._todo(TODAY + timedelta(days=3))
        self.assertEqual(todo.qy_due_bucket, DUE_SOON)
        todo.write({'date_deadline': TODAY + timedelta(days=30)})
        self.assertEqual(todo.qy_due_bucket, DUE_LATER)
        todo.write({'date_deadline': TODAY - timedelta(days=2)})
        self.assertEqual((todo.qy_due_bucket, todo.qy_overdue_days), (DUE_OVERDUE, 2))

    @freeze_time(AFTER_MIDNIGHT_TAIPEI_UTC)
    def test_today_follows_owner_timezone(self):
        """台灣凌晨（UTC 還是前一天）：昨天到期的要算已逾期，不能晚 8 小時才換區"""
        todo = self._fixed(TODAY, DAILY_SMALL)
        self.assertEqual((todo.qy_due_bucket, todo.qy_overdue_days), (DUE_OVERDUE, 1))
        self.assertEqual(todo.qy_penalty_total, DAILY_SMALL)

    # ------------------------------------------------------------------
    # 罰款
    # ------------------------------------------------------------------
    @freeze_time(NOW_UTC)
    def test_fixed_penalty_total_is_days_times_daily(self):
        """「這個你已經被罰了三十萬」：逾期 20 天 × 一天一萬五"""
        days = 20
        todo = self._fixed(TODAY - timedelta(days=days), DAILY_BIG, qy_penalty_note='契約第 17 條')
        self.assertEqual(todo.qy_penalty_daily, DAILY_BIG)
        self.assertEqual(todo.qy_penalty_total, days * DAILY_BIG)
        self.assertEqual(todo.qy_penalty_note, '契約第 17 條')

    @freeze_time(NOW_UTC)
    def test_no_penalty_basis_zeroes_amounts(self):
        """沒有罰款：帶了金額也不收；定額改回沒有罰款，金額歸零"""
        plain = self._todo(TODAY - timedelta(days=5), qy_penalty_daily=DAILY_BIG)
        self.assertEqual((plain.qy_penalty_daily, plain.qy_penalty_total), (0.0, 0.0))
        fixed = self._fixed(TODAY - timedelta(days=5), DAILY_BIG)
        fixed.write({'qy_penalty_basis': 'none'})
        self.assertEqual((fixed.qy_penalty_daily, fixed.qy_penalty_total), (0.0, 0.0))

    @freeze_time(NOW_UTC)
    def test_soon_item_has_no_total_yet(self):
        soon = self._fixed(TODAY + timedelta(days=2), DAILY_BIG)
        self.assertEqual((soon.qy_due_bucket, soon.qy_penalty_total), (DUE_SOON, 0.0))

    # ------------------------------------------------------------------
    # 日期過了：排程重算
    # ------------------------------------------------------------------
    def test_refresh_moves_bucket_after_date_passes(self):
        with freeze_time(NOW_UTC):
            todo = self._fixed(TODAY + timedelta(days=1), DAILY_SMALL)
            far = self._todo(TODAY + timedelta(days=DUE_SOON_DAYS + 2))
            self.assertEqual((todo.qy_due_bucket, far.qy_due_bucket), (DUE_SOON, DUE_LATER))
        # 三天後：第一筆逾期 2 天；第二筆進到 7 天內
        with freeze_time('2026-11-21 02:00:00'):
            changed = self.Activity._qy_todo_refresh_due_state()
            self.assertGreaterEqual(changed, 2)
            self.assertEqual((todo.qy_due_bucket, todo.qy_overdue_days), (DUE_OVERDUE, 2))
            self.assertEqual(todo.qy_penalty_total, 2 * DAILY_SMALL)
            self.assertEqual(far.qy_due_bucket, DUE_SOON)
            # 同一天再跑一次：沒有東西要改
            self.assertEqual(self.Activity._qy_todo_refresh_due_state(), 0)

    # ------------------------------------------------------------------
    # 清單：使用者看到的順序
    # ------------------------------------------------------------------
    def _list_arch(self):
        return etree.fromstring(self.env.ref(LIST_VIEW_XMLID).arch)

    def _client_group_call(self, arch):
        """照畫面的做法問分組（web/static/src/model/relational_model/relational_model.js）：
        加總＝清單上有 aggregator 的欄位；排序只留「分組欄位」與「有加總的欄位」那幾項"""
        group_by = arch.get('default_group_by')
        aggregated = [
            node.get('name') for node in arch.iter('field')
            if node.get('name') != group_by and self.Activity._fields[node.get('name')].aggregator]
        order_terms = [
            term.strip() for term in arch.get('default_order').split(',')
            if term.split()[0] == group_by or term.split()[0] in aggregated]
        aggregates = ['%s:%s' % (name, self.Activity._fields[name].aggregator) for name in aggregated]
        result = self.Activity.with_user(self.user).web_read_group(
            [('user_id', '=', self.user.id)], aggregates, [group_by], orderby=', '.join(order_terms))
        return [group[group_by] for group in result['groups']]

    @freeze_time(NOW_UTC)
    def test_list_groups_soon_first_then_overdue_then_later(self):
        """清單預設照到期狀況分區，由上到下：即將逾期 → 已逾期 → 之後。

        已逾期那一區的累計罰款合計最大：排序第一項不是分區欄位的話，畫面會把它排到最上面
        （12-20 在 8069 實看到的就是這樣）。
        """
        self._fixed(TODAY - timedelta(days=20), DAILY_BIG)
        self._fixed(TODAY + timedelta(days=1), DAILY_SMALL)
        self._todo(TODAY + timedelta(days=60))
        arch = self._list_arch()
        self.assertEqual(arch.get('default_group_by'), 'qy_due_bucket')
        self.assertEqual(self._client_group_call(arch), [DUE_SOON, DUE_OVERDUE, DUE_LATER])
        self.assertFalse(self.Activity._fields['qy_overdue_days'].aggregator, '逾期天數不加總')

    @freeze_time(NOW_UTC)
    def test_list_orders_by_penalty_inside_each_bucket(self):
        """同一區裡罰得多的在前：已逾期看累計罰款，即將逾期看每日罰款；沒有罰款的照截止日"""
        order = self._list_arch().get('default_order')
        # 已逾期：小額拖很久（40 天 × 1,000＝40,000）＞大額剛逾期（2 天 × 15,000＝30,000）＞沒罰款
        long_small = self._fixed(TODAY - timedelta(days=40), DAILY_SMALL, summary='小額拖很久')
        new_big = self._fixed(TODAY - timedelta(days=2), DAILY_BIG, summary='大額剛逾期')
        no_penalty = self._todo(TODAY - timedelta(days=90), summary='沒罰款的老帳')
        overdue = self.Activity.search(
            [('user_id', '=', self.user.id), ('qy_due_bucket', '=', DUE_OVERDUE)], order=order)
        self.assertEqual(overdue.mapped('summary'), ['小額拖很久', '大額剛逾期', '沒罰款的老帳'])
        self.assertEqual(overdue.mapped('qy_penalty_total'), [40 * DAILY_SMALL, 2 * DAILY_BIG, 0.0])
        self.assertEqual(overdue, long_small + new_big + no_penalty)
        # 即將逾期：一天一萬五的排在一天一千的前面，即使它比較晚到期；沒罰款的最後
        self._fixed(TODAY + timedelta(days=1), DAILY_SMALL, summary='一千明天到')
        self._fixed(TODAY + timedelta(days=6), DAILY_BIG, summary='一萬五六天後')
        self._todo(TODAY, summary='沒罰款今天到')
        soon = self.Activity.search(
            [('user_id', '=', self.user.id), ('qy_due_bucket', '=', DUE_SOON)], order=order)
        self.assertEqual(soon.mapped('summary'), ['一萬五六天後', '一千明天到', '沒罰款今天到'])

    # ------------------------------------------------------------------
    # 新增待辦精靈
    # ------------------------------------------------------------------
    @freeze_time(NOW_UTC)
    def test_create_wizard_passes_penalty(self):
        form = Form(self.env['qy.todo.create.wizard'].with_user(self.user))
        form.summary = '補送施工計畫'
        form.date_deadline = TODAY - timedelta(days=3)
        form.penalty_basis = 'fixed'
        form.penalty_daily = DAILY_SMALL
        form.penalty_note = '品管要點'
        form.save().action_create()
        todo = self.Activity.search([('user_id', '=', self.user.id), ('summary', '=', '補送施工計畫')])
        self.assertEqual(len(todo), 1)
        self.assertEqual((todo.qy_penalty_basis, todo.qy_penalty_daily, todo.qy_penalty_note),
                         ('fixed', DAILY_SMALL, '品管要點'))
        self.assertEqual(todo.qy_penalty_total, 3 * DAILY_SMALL)

    def test_standalone_project_must_be_readable(self):
        """掛上去的專案要自己讀得到：別家公司的專案不能掛"""
        other_company = self.env['res.company'].create({'name': 'QY 待辦測試別家公司'})
        hidden = self.env['project.project'].with_company(other_company).create(
            {'name': '別家公司的專案', 'company_id': other_company.id})
        with self.assertRaises(AccessError):
            self._todo(TODAY, qy_project_id=hidden.id)
