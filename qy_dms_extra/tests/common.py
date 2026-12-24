# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
import base64

from odoo.tests import new_test_user

MARK = 'QYDMSX'                      # 測試資料的名稱記號
CONTENT = base64.b64encode('QYDMSX 測試內容'.encode())
DMS_USER_GROUPS = 'base.group_user,dms.group_dms_user'


class QyDmsCommon:
    """建一組互相隔離的人與資料夾：

    * alice、dave：存取群組 G_full（可建立、修改、刪除）的成員，看得到 D1。
    * carol：G_ro（只能讀）的成員，也看得到 D1。
    * bob：只在 G_other，看不到 D1，只看得到 D2。
    * 公司二的資料夾 D_c2，alice 不屬於公司二。
    """

    @classmethod
    def _setup_dms(cls):
        env = cls.env
        cls.company2 = env['res.company'].create({'name': MARK + ' 公司二'})
        cls.alice = new_test_user(env, login=MARK + '_alice', groups=DMS_USER_GROUPS)
        cls.dave = new_test_user(env, login=MARK + '_dave', groups=DMS_USER_GROUPS)
        cls.carol = new_test_user(env, login=MARK + '_carol', groups=DMS_USER_GROUPS)
        cls.bob = new_test_user(env, login=MARK + '_bob', groups=DMS_USER_GROUPS)
        cls.manager = new_test_user(env, login=MARK + '_mgr', groups=DMS_USER_GROUPS + ',dms.group_dms_manager')
        Access = env['dms.access.group']
        cls.g_full = Access.create({
            'name': MARK + ' 完整權限', 'perm_create': True, 'perm_write': True, 'perm_unlink': True,
            'explicit_user_ids': [(6, 0, (cls.alice + cls.dave + cls.manager).ids)]})
        cls.g_ro = Access.create({
            'name': MARK + ' 只讀', 'explicit_user_ids': [(6, 0, cls.carol.ids)]})
        cls.g_other = Access.create({
            'name': MARK + ' 另一組', 'perm_create': True, 'perm_write': True, 'perm_unlink': True,
            'explicit_user_ids': [(6, 0, cls.bob.ids)]})
        cls.storage = env['dms.storage'].create({'name': MARK + ' 儲存', 'save_type': 'database'})
        cls.d1 = cls._directory(MARK + ' D1', cls.g_full + cls.g_ro)
        cls.d2 = cls._directory(MARK + ' D2', cls.g_other)
        storage2 = env['dms.storage'].create(
            {'name': MARK + ' 儲存二', 'save_type': 'database', 'company_id': cls.company2.id})
        cls.d_c2 = cls._directory(MARK + ' DC2', cls.g_full, storage=storage2)

    @classmethod
    def _directory(cls, name, groups, parent=None, storage=None, **extra):
        vals = {'name': name, 'group_ids': [(6, 0, groups.ids)]}
        if parent:
            vals['parent_id'] = parent.id
        else:
            vals.update({'is_root_directory': True, 'storage_id': (storage or cls.storage).id})
        vals.update(extra)
        return cls.env['dms.directory'].create(vals)

    @classmethod
    def _file(cls, directory, name=None, **extra):
        vals = {'name': name or MARK + ' 檔案.txt', 'directory_id': directory.id, 'content': CONTENT}
        vals.update(extra)
        return cls.env['dms.file'].create(vals)

    def _trash_search(self, user, model='dms.file'):
        """跟垃圾桶選單同一個查詢：使用者身分、active_test=False、限垃圾桶裡的。"""
        return self.env[model].with_user(user).with_context(active_test=False).search(
            [('qy_trashed_date', '!=', False)])  # 示範資料可能也有垃圾桶項目，比對時各測試自己用 MARK 過濾或用 assertIn
