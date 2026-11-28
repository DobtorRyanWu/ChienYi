# -*- coding: utf-8 -*-
"""C1（F-x2，2026-11-28）：期限待辦清單的工程名稱只給「讀得到那個工程」的人。

清單以呼叫者自己的權限讀單據，工程名稱原本用 sudo 帶出——帳號讀得到單據、讀不到工程時，等於把工程真名洩給他。
"""
from datetime import date

from freezegun import freeze_time

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

FROZEN_NOW = '2026-11-05 04:00:00'
SECRET_NAME = 'DLLABEL 機密工程名'


@tagged('post_install', '-at_install', 'construction_portal')
class TestDeadlineProjectLabel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.project = env['project.project'].create({
            'name': SECRET_NAME, 'code': 'DLLABEL', 'project_type': 'general', 'state': 'construction',
            'privacy_visibility': 'followers'})
        category = env['supervision.document.category'].create({'name': 'DLLABEL 分類'})
        cls.doc = env['supervision.document'].create({
            'name': 'DLLABEL 文件', 'project_id': cls.project.id, 'document_category_id': category.id,
            'due_date': date(2026, 11, 6), 'state': 'draft'})
        Users = env['res.users'].with_context(no_reset_password=True)
        cls.candidates = {}
        for login, groups in (
                ('dllabel_op', ['base.group_user', 'construction_supervision_base.group_operator']),
                ('dllabel_sub', ['construction_supervision_base.group_portal_subscriber']),
                ('dllabel_pu', ['construction_supervision_base.group_portal_user'])):
            cls.candidates[login] = Users.create({
                'name': login, 'login': login, 'groups_id': [(6, 0, [env.ref(g).id for g in groups])]})

    @freeze_time(FROZEN_NOW)
    def test_project_name_only_when_project_readable(self):
        """結論：查證後關掉（造不出「讀得到單據、讀不到工程」的帳號）。
        試過後台作業人員（operator）、前台訂閱者、前台使用者（非成員）三種帳號，工程隱私設成「只限追蹤者」：
        讀得到單據的人（operator、admin）工程也讀得到；前台非成員兩者都讀不到、清單是空的。
        本測試鎖住這個關係：清單出現的工程名稱，必須是該帳號自己讀得到的工程。"""
        seen_readable = False
        for login, user in self.candidates.items():
            env = self.env(user=user)
            can_project = bool(env['project.project'].search_count([('id', '=', self.project.id)]))
            items = [i for i in env['project.project']._cy_deadline_data()['items'] if i['res_id'] == self.doc.id]
            for item in items:
                self.assertTrue(can_project, f'{login}：讀不到工程卻在清單看到工程名稱 {item["project_name"]!r}')
            seen_readable = seen_readable or bool(items)
        self.assertTrue(seen_readable, '前提：至少有一種帳號讀得到單據（防恆真）')
