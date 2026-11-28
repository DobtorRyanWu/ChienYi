# -*- coding: utf-8 -*-
"""I2（2026-11-28）：營造方範圍協作者（前台營造帳號、受邀編輯）在線上文件存版本。

dobtor_doc_editor 的 action_save_version 把版本寫進 versions_data（備註在 label），再用 message_post 在 chatter 留一則摘要；
受限帳號建 chatter 訊息會被擋（合約 §0b-24），整個存版本就失敗。沒裝 dobtor 文件編輯器的庫整個 skip。
"""
from odoo.tests import tagged

from .test_scope_rules import DashScopeCase

DOC = 'doc.document'
DOC_PORTAL_GROUP = 'dobtor_doc_editor.group_doc_portal'
DOC_EDITOR_GROUP = 'dobtor_doc_editor.group_doc_editor'
VERSION_LABEL = 'DASH 營造方版本備註'


@tagged('post_install', '-at_install', 'construction_company_dashboard')
class TestContractorSaveVersion(DashScopeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if DOC not in cls.env:
            return
        env = cls.env
        cls.portal_a.write({'groups_id': [(4, env.ref(DOC_PORTAL_GROUP).id)]})
        cls.sup.write({'groups_id': [(4, env.ref(DOC_EDITOR_GROUP).id)]})
        cls.doc = env[DOC].with_user(cls.sup).create({
            'name': 'DASH 存版本文件', 'content_html': '<p>內容</p>', 'company_id': cls.co_s.id})
        cls.doc.sudo().collaborator_ids = [(6, 0, cls.portal_a.ids)]

    def setUp(self):
        super().setUp()
        if DOC not in self.env:
            self.skipTest('這個庫沒有裝 dobtor 文件編輯器')

    def test_contractor_collaborator_can_save_version(self):
        doc = self._env_of(self.portal_a)[DOC].browse(self.doc.id)
        before = len(self.doc.sudo().versions_data or [])
        result = doc.action_save_version(VERSION_LABEL)
        self.doc.invalidate_recordset()
        versions = self.doc.sudo().versions_data or []
        self.assertEqual(len(versions), before + 1, '版本多一筆')
        self.assertEqual(versions[-1]['label'], VERSION_LABEL, '備註在 versions_data（chatter 摘要看不到也沒關係）')
        self.assertEqual(versions[-1]['author_id'], self.portal_a.id, '版本的作者記本人')
        self.assertEqual(result['version_number'], versions[-1]['version_no'])
