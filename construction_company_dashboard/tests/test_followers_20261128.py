# -*- coding: utf-8 -*-
"""受限帳號自己訂閱（message_subscribe）後，看到的資料不會變多（2026-11-28 待辦「追蹤者」查證）。

核心 mail.thread.message_subscribe 在「只加自己」時先要求對那筆單據有讀取權（mail_thread.py:4373-4377），
沒有就回 False；加別人要寫入權。所以追蹤者身分不會讓人讀到原本讀不到的單據。
本檔把這個現況鎖住：受限帳號對讀不到的單據訂閱 → 沒有任何追蹤者列；對讀得到的單據訂閱後，可見資料集合不變。
"""
from odoo.tests import tagged

from .test_role_accounts import RoleMatrixCase

TRACKED_MODELS = ('payment.estimate', 'project.project', 'project.task')


@tagged('post_install', '-at_install', 'construction_company_dashboard')
class TestSelfSubscribeNoGain(RoleMatrixCase):

    def _visible(self, user):
        return {model: set(self.env[model].with_user(user).search([]).ids) for model in TRACKED_MODELS}

    def test_subscribe_unreadable_record_gives_nothing(self):
        foreign = self.docs[('payment.estimate', self.co_b)].filtered(lambda e: e.project_id == self.p_b)
        self.assertTrue(foreign, '前提：夾具有營造廠 B 的估驗')
        for user in (self.cb, self.mgr_a):
            self.assertFalse(foreign.with_user(user).search_count([('id', '=', foreign.id)]), f'{user.login}：前提讀不到')
            result = foreign.with_user(user).message_subscribe(partner_ids=[user.partner_id.id])
            self.assertFalse(result, f'{user.login}：對讀不到的單據訂閱要回 False')
            followers = self.env['mail.followers'].sudo().search([
                ('res_model', '=', foreign._name), ('res_id', '=', foreign.id),
                ('partner_id', '=', user.partner_id.id)])
            self.assertFalse(followers, f'{user.login}：不可留下追蹤者列')

    def test_subscribe_readable_record_does_not_widen_visibility(self):
        own = self.docs[('payment.estimate', self.co_a)].filtered(lambda e: e.project_id == self.p_a)
        task = self.tasks[self.p_a]
        for user in (self.cb, self.mgr_a, self.sb):
            before = self._visible(user)
            own.with_user(user).message_subscribe(partner_ids=[user.partner_id.id])
            task.with_user(user).message_subscribe(partner_ids=[user.partner_id.id])
            self.env.invalidate_all()
            self.assertEqual(self._visible(user), before, f'{user.login}：訂閱自己讀得到的單據後，可見資料不變')

    def test_followers_of_unreadable_record_not_exposed(self):
        """S4-c：受限帳號讀 mail.followers 時，讀不到的單據的追蹤者列也不能看到（否則洩漏「別家有這張單、誰在追蹤」）。"""
        foreign = self.docs[('payment.estimate', self.co_b)].filtered(lambda e: e.project_id == self.p_b)
        foreign.sudo().message_subscribe(partner_ids=[self.sup.partner_id.id])
        self.env.invalidate_all()
        self.assertTrue(self.env['mail.followers'].sudo().search_count([
            ('res_model', '=', foreign._name), ('res_id', '=', foreign.id)]), '前提：別家估驗有追蹤者列')
        for user in (self.cb, self.mgr_a):
            seen = self.env['mail.followers'].with_user(user).search([
                ('res_model', '=', foreign._name), ('res_id', '=', foreign.id)])
            self.assertFalse(seen, f'{user.login}：不應讀到讀不到的單據的追蹤者列')
        # 對照：監造方後台人員（不受限）讀得到同一張單據的追蹤者列，證明上面的 0 是被擋而不是查不到
        self.assertTrue(self.env['mail.followers'].with_user(self.sup).search([
            ('res_model', '=', foreign._name), ('res_id', '=', foreign.id)]), '對照：不受限的後台人員讀得到')
