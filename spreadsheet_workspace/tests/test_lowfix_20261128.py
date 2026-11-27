# -*- coding: utf-8 -*-
"""試算表工作區低風險修正（2026-11-28）。

A2 模板與試算表也不能改掛到自己沒有權限的公司（資料夾 D2 已擋；規則只查寫入前的舊值）
A5 只有試算表管理員能把模板清成「所有公司共用」（company_id 留空）
A3 系統內建的試算表儀表板（spreadsheet.dashboard，同樣走 OCA 的修改記錄）也要有寫入權才能動它的操作列
"""
import json

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import tagged

from .common import SHEET_ID, USER_GROUP, WorkspaceCommon

DASHBOARD_MODEL = 'spreadsheet.dashboard'


@tagged('post_install', '-at_install', 'spreadsheet_workspace')
class TestWorkspaceLowFix(WorkspaceCommon):

    # ── A2 ──
    def test_a2_template_cannot_be_moved_to_foreign_company(self):
        manager = self._make_user('ws_a2_mgr', 'spreadsheet_oca.group_manager')
        self.assertNotIn(self.company_b, manager.company_ids)
        template = self.Template.with_user(manager).create({'name': 'A2 模板', 'company_id': self.company_a.id})
        with self.assertRaises(ValidationError):
            template.with_user(manager).write({'company_id': self.company_b.id})
        template.invalidate_recordset()
        self.assertEqual(template.company_id, self.company_a)

    def test_a2_spreadsheet_cannot_be_moved_to_foreign_company(self):
        user = self._make_user('ws_a2_user', USER_GROUP)
        sheet = self.Sheet.with_user(user).create({'name': 'A2 試算表', 'company_id': self.company_a.id})
        with self.assertRaises(ValidationError):
            sheet.with_user(user).write({'company_id': self.company_b.id})
        sheet.invalidate_recordset()
        self.assertEqual(sheet.company_id, self.company_a)

    def test_a2_inside_allowed_companies_and_sudo_still_work(self):
        manager = self._make_user('ws_a2_mgr2', 'spreadsheet_oca.group_manager')
        template = self.Template.with_user(manager).create({'name': 'A2 模板 2', 'company_id': self.company_a.id})
        template.with_user(manager).write({'company_id': False})
        template.with_user(manager).write({'company_id': self.company_a.id})
        template.sudo().write({'company_id': self.company_b.id})
        self.assertEqual(template.company_id, self.company_b)

    # ── A5 ──
    def test_a5_plain_user_cannot_create_global_template(self):
        user = self._make_user('ws_a5_user', USER_GROUP)
        with self.assertRaises(ValidationError):
            self.Template.with_user(user).create({'name': 'A5 全公司模板', 'company_id': False})
        # 一般使用者建立自己公司的模板（預設值＝目前公司）照常
        own = self.Template.with_user(user).create({'name': 'A5 自己公司的模板'})
        self.assertEqual(own.company_id, self.company_a)

    def test_a5_manager_may_create_and_clear_company(self):
        template = self.Template.with_user(self.manager).create({'name': 'A5 管理員的全公司模板', 'company_id': False})
        self.assertFalse(template.company_id)
        template.with_user(self.manager).write({'company_id': self.company_a.id})
        template.with_user(self.manager).write({'company_id': False})
        self.assertFalse(template.company_id)

    # ── A3 ──
    def _dashboard(self):
        Dashboard = self.env[DASHBOARD_MODEL].sudo()
        dashboard = Dashboard.search([], limit=1)
        if dashboard:
            return dashboard
        group = self.env['spreadsheet.dashboard.group'].sudo().create({'name': 'WS A3 群組'})
        return Dashboard.create({'name': 'WS A3 儀表板', 'dashboard_group_id': group.id})

    def test_a3_internal_user_cannot_inject_dashboard_revision(self):
        dashboard = self._dashboard()
        plain = self._make_user('ws_a3_plain')
        vals = {
            'model': DASHBOARD_MODEL, 'res_id': dashboard.id, 'type': 'REMOTE_REVISION', 'client_id': 'ws-a3',
            'server_revision_id': 'START_REVISION', 'next_revision_id': 'ws-a3-next',
            'commands': json.dumps({'type': 'REMOTE_REVISION', 'version': 1, 'commands': [
                {'type': 'UPDATE_CELL', 'sheetId': SHEET_ID, 'col': 0, 'row': 0, 'content': 'POISON'}]}),
        }
        with self.assertRaises(AccessError):
            self.Revision.with_user(plain).create(vals)
        self.assertFalse(self.Revision.search([('model', '=', DASHBOARD_MODEL), ('res_id', '=', dashboard.id),
                                               ('client_id', '=', 'ws-a3')]))

    # ── A1／A4：既有髒資料的 post-migrate ──
    def _run_cleanup(self):
        import importlib.util
        import pathlib
        path = pathlib.Path(__file__).resolve().parents[1] / 'migrations' / '18.0.1.0.3' / 'post-migrate.py'
        spec = importlib.util.spec_from_file_location('ws_post_migrate_1_0_3', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.env.flush_all()
        module.migrate(self.env.cr, '18.0.1.0.2')

    def test_a4_orphan_revisions_are_removed_but_real_ones_kept(self):
        sheet = self.Sheet.create({'name': 'A4 試算表'})
        vals = {'type': 'REMOTE_REVISION', 'client_id': 'ws-a4', 'server_revision_id': 'START_REVISION',
                'next_revision_id': 'ws-a4-next', 'commands': json.dumps({'type': 'REMOTE_REVISION', 'commands': []})}
        keep = self.Revision.sudo().create(dict(vals, model='spreadsheet.spreadsheet', res_id=sheet.id))
        orphan = self.Revision.sudo().create(dict(vals, model='spreadsheet.spreadsheet', res_id=987654321))
        orphan_template = self.Revision.sudo().create(dict(vals, model='spreadsheet.workspace.template', res_id=987654321))
        self._run_cleanup()
        self.env.invalidate_all()
        self.assertTrue(keep.exists(), '對得到記錄的操作列不能動')
        self.assertFalse(orphan.exists(), '對不到試算表的操作列要清掉')
        self.assertFalse(orphan_template.exists(), '對不到模板的操作列要清掉')

    def test_a1_foreign_company_folders_are_only_listed_not_changed(self):
        folder = self.Folder.sudo().create({'name': 'A1 資料夾', 'company_id': self.company_a.id})
        child = self.Folder.sudo().create({'name': 'A1 子資料夾', 'company_id': self.company_b.id, 'parent_id': folder.id})
        self._run_cleanup()
        self.env.invalidate_all()
        self.assertEqual(child.company_id, self.company_b, '掛錯公司的只列出，不改')
        self.assertTrue(folder.exists() and child.exists())
