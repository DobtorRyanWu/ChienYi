# -*- coding: utf-8 -*-
"""文件範本每家公司各一份、別家公司的人寫工項：2026-12-11 審查第 1 輪的重現案例（留作回歸）。

F1、F2、F2b、F3 修前實跑都失敗（logs/td_dash_staff_20261211_135950.log），修法見 dobtor_doc_editor
models/doc_template_company_guard.py（改完再查一次）與 doc_template.py _doc_variant_for(include_archived)。
F4（工項的上層工項掛到別家工程）修前就擋住了（construction_supervision_base relational_input_guard），留作對照。"""
from odoo.api import call_kw
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .test_access_switch import SwitchTools
from .test_role_accounts import RoleMatrixCase
from odoo.addons.construction_supervision_base.models import access_features as af

CON, BOSS = af.SIDE_CONTRACTOR, af.TIER_BOSS


@tagged('post_install', '-at_install', 'doc_template_company')
class TestDocTemplateCompanyGuard(RoleMatrixCase, SwitchTools):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'doc.template' not in cls.env.registry or 'company_id' not in cls.env['doc.template']._fields:
            return
        cls.shared = cls.env.ref('dobtor_doc_editor.template_meeting_record')
        groups = ['construction_supervision_base.group_supervisor_admin']
        cls.staff_s = cls._user('rv5_staff_s', groups, company=cls.co_s, companies=cls.co_s)
        cls.staff_s2 = cls._user('rv5_staff_s2', groups, company=cls.co_s2, companies=cls.co_s2)

    def setUp(self):
        super().setUp()
        if 'company_id' not in self.env['doc.template']._fields:
            self.skipTest('沒有範本所屬公司')
        Switch = self.env['construction.access.switch']
        Switch.search([]).unlink()
        Switch._seed_missing()

    def _copy(self, user, template=None):
        Template = self.env['doc.template'].with_user(user)
        action = call_kw(Template, 'action_copy_for_company', [(template or self.shared).ids], {})
        return self.env['doc.template'].browse(action['res_id'])

    # F1 (medium-high, 推論＋讀碼：核心 write 只在改之前查規則，沒有改完再查)
    # 文件編輯者（公司員工）把自己公司那份的欄位「搬」到全站共用範本：
    # 預期 AccessError；推論實際成功（共用範本多出一個欄位）。partner 路徑有 post-check，編輯者路徑沒有。
    def test_editor_moves_field_into_shared_template(self):
        mine = self._copy(self.staff_s)
        self.assertTrue(self.shared.signer_ids and mine.field_ids, '前提：樣板有簽約人、欄位')
        field = mine.field_ids[:1]
        before = len(self.shared.sudo().field_ids)
        try:
            with self.env.cr.savepoint():
                field.with_user(self.staff_s).write({
                    'template_id': self.shared.id, 'signer_id': self.shared.signer_ids[:1].id})
        except AccessError:
            pass
        self.assertEqual(len(self.shared.sudo().field_ids), before, '編輯者不能把欄位塞進全站共用範本')

    # F2 (medium-high, 推論)：編輯者把自己那份的所屬公司改成別家公司 → 別家公司產生文件改用這份（_doc_variant_for 用 sudo 挑）
    def test_editor_repoints_template_to_other_company(self):
        mine = self._copy(self.staff_s)
        try:
            with self.env.cr.savepoint():
                mine.with_user(self.staff_s).write({'company_id': self.co_s2.id})
        except AccessError:
            pass
        self.assertEqual(self.shared._doc_variant_for(self.co_s2), self.shared,
                         '別家公司產生文件不能改用編輯者掛過去的範本')

    # F2b (low-medium, 推論)：編輯者把自己那份清成「全站共用」（空白）→ 變成共用範本、自己之後改不回來
    def test_editor_blanks_company_of_own_template(self):
        mine = self._copy(self.staff_s)
        try:
            with self.env.cr.savepoint():
                mine.with_user(self.staff_s).write({'company_id': False})
        except AccessError:
            pass
        self.assertTrue(mine.sudo().company_id, '編輯者不能把自己那份變成全站共用')

    # F3 (low-medium, 推論)：公司版本被封存後再按「複製成本公司的版本」→ _doc_variant_for 只找 active，
    # 又複製一份撞 unique(source_template_id, company_id) → 使用者看到 IntegrityError 而不是友善訊息／打開原本那份
    def test_copy_after_archiving_variant(self):
        mine = self._copy(self.staff_s)
        mine.sudo().active = False
        again = self._copy(self.staff_s)    # 修前：撞唯一約束（UniqueViolation）；修後：打開被封存的那一份
        self.assertEqual(again, mine)

    # 修法的對照：自己公司那份照常改得了、封存得了（改完再查不會誤擋）
    def test_editor_still_edits_own_copy(self):
        mine = self._copy(self.staff_s)
        mine.with_user(self.staff_s).write({'name': '本公司版本 改名'})
        mine.field_ids[:1].with_user(self.staff_s).write({'placeholder_text': '本公司欄位 改佔位符'})
        mine.with_user(self.staff_s).write({'active': False})
        self.assertEqual((mine.name, mine.active), ('本公司版本 改名', False))

    # F4：別家公司的人把工項的上層工項掛到別家工程的工項上（修前就擋住：relational_input_guard）
    def test_partner_task_parent_in_other_project(self):
        Task = self.env['project.task']
        foreign = self.tasks[self.p_b]
        self.assertFalse(Task.with_user(self.cb).search([('id', '=', foreign.id)]), '前提：看不到別家工程的工項')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                Task.with_user(self.cb).create({
                    'name': 'rv5 子任務塞進別家', 'project_id': self.p_a.id, 'parent_id': foreign.id})

    def test_partner_task_reparent_to_foreign_task(self):
        Task = self.env['project.task']
        own = Task.with_user(self.cb).create({'name': 'rv5 自己的', 'project_id': self.p_a.id})
        foreign = self.tasks[self.p_b]
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                own.write({'parent_id': foreign.id})

    # F5：無工程（私人任務）不可建／不可改成無工程
    def test_partner_private_task_denied(self):
        Task = self.env['project.task']
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                Task.with_user(self.cb).create({'name': 'rv5 私人任務'})
        own = Task.with_user(self.cb).create({'name': 'rv5 自己的2', 'project_id': self.p_a.id})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                own.write({'project_id': False})

    # F6：不是自己建的工項不能透過附件／留言／活動當通行證動到
    def test_partner_cannot_schedule_activity_on_host_task(self):
        host_task = self.env['project.task'].create({'name': 'rv5 站主工項', 'project_id': self.p_a.id})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                host_task.with_user(self.cb).activity_schedule(
                    'mail.mail_activity_data_todo', summary='rv5 別家排的活動')
