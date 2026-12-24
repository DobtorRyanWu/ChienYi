# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from ..constants import ACTIVITY_TYPE_XMLID, REQUEST_STATE_CANCEL, REQUEST_STATE_DONE, REQUEST_STATE_PENDING
from .common import CONTENT, MARK, QyDmsCommon

OVERDUE_DAYS = 2
DUE_DAYS = 5


@tagged('post_install', '-at_install')
class TestFileRequest(QyDmsCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_dms()
        cls.Request = cls.env['qy.dms.file.request']

    def _request(self, requester=None, assignee=None, directory=None, **extra):
        vals = {
            'name': MARK + ' 營業登記證', 'directory_id': (directory or self.d1).id,
            'assignee_id': (assignee or self.bob).id,
            'due_date': fields.Date.today() + timedelta(days=DUE_DAYS),
        }
        vals.update(extra)
        return self.Request.with_user(requester or self.alice).create(vals)

    def _todo(self, request, user=None):
        activities = self.env['mail.activity'].sudo().search(
            [('res_model', '=', request._name), ('res_id', '=', request.id)])
        return activities.filtered(lambda a: not user or a.user_id == user)

    def test_create_schedules_activity(self):
        r = self._request()
        self.assertEqual(r.state, REQUEST_STATE_PENDING)
        self.assertEqual(r.requester_id, self.alice)
        todo = self._todo(r)
        self.assertEqual(len(todo), 1)
        self.assertEqual(todo.user_id, self.bob)
        self.assertEqual(todo.date_deadline, r.due_date)
        self.assertEqual(todo.activity_type_id, self.env.ref(ACTIVITY_TYPE_XMLID))

    def test_assignee_uploads_into_folder_without_folder_access(self):
        """bob 對 D1 沒有任何權限，仍能上傳被要求的文件；檔案落在請求指定的資料夾。"""
        with self.assertRaises(AccessError):
            self.env['dms.file'].with_user(self.bob).create(
                {'name': MARK + ' 直接傳', 'directory_id': self.d1.id, 'content': CONTENT})
        r = self._request()
        r.with_user(self.bob).action_fulfil(MARK + ' 登記證.pdf', CONTENT)
        self.assertEqual(r.state, REQUEST_STATE_DONE)
        self.assertTrue(r.done_date)
        self.assertEqual(r.file_name, MARK + ' 登記證.pdf')
        f = r.sudo().file_id
        self.assertEqual(f.directory_id, self.d1)
        self.assertEqual(f.create_uid, self.bob)
        self.assertFalse(self._todo(r), '活動要結束')
        # 對方看不到資料夾這件事不變：他還是讀不到那個檔案
        with self.assertRaises(AccessError):
            f.with_user(self.bob).read(['name'])

    def test_upload_name_conflict_gets_suffix(self):
        self._file(self.d1, MARK + ' 登記證.pdf')
        r = self._request()
        r.with_user(self.bob).action_fulfil(MARK + ' 登記證.pdf', CONTENT)
        self.assertNotEqual(r.file_name, MARK + ' 登記證.pdf')

    def test_only_assignee_can_upload(self):
        r = self._request()
        for user in (self.dave, self.carol, self.alice):
            with self.assertRaises(AccessError):
                r.with_user(user).action_fulfil(MARK + ' x.pdf', CONTENT)
        self.assertEqual(r.state, REQUEST_STATE_PENDING)
        self.assertFalse(r.sudo().file_id)

    def test_cannot_upload_twice_or_after_cancel(self):
        r = self._request()
        r.with_user(self.bob).action_fulfil(MARK + ' a.pdf', CONTENT)
        with self.assertRaises(UserError):
            r.with_user(self.bob).action_fulfil(MARK + ' b.pdf', CONTENT)
        r2 = self._request()
        r2.with_user(self.alice).action_cancel()
        with self.assertRaises(UserError):
            r2.with_user(self.bob).action_fulfil(MARK + ' c.pdf', CONTENT)

    def test_upload_needs_content(self):
        r = self._request()
        with self.assertRaises(UserError):
            r.with_user(self.bob).action_fulfil('', CONTENT)
        with self.assertRaises(UserError):
            r.with_user(self.bob).action_fulfil(MARK + ' a.pdf', False)

    def test_wizard_flow(self):
        r = self._request()
        wiz = self.env['qy.dms.file.request.upload'].with_user(self.bob).create(
            {'request_id': r.id, 'file_name': MARK + ' w.pdf', 'content': CONTENT})
        wiz.action_confirm()
        self.assertEqual(r.state, REQUEST_STATE_DONE)

    def test_state_fields_protected_from_rpc(self):
        r = self._request()
        for vals in ({'state': REQUEST_STATE_DONE}, {'file_name': 'x'}, {'done_date': fields.Datetime.now()},
                     {'requester_id': self.bob.id}):
            with self.assertRaises(AccessError, msg=str(vals)):
                r.with_user(self.alice).write(vals)
        with self.assertRaises(AccessError):
            self._request(state=REQUEST_STATE_DONE)
        with self.assertRaises(AccessError):
            self._request(requester_id=self.bob.id)
        self.assertEqual(r.state, REQUEST_STATE_PENDING)

    def test_assignee_cannot_edit_request(self):
        r = self._request()
        with self.assertRaises(AccessError):
            r.with_user(self.bob).write({'name': '改掉'})
        with self.assertRaises(AccessError):
            r.with_user(self.bob).unlink()
        with self.assertRaises(AccessError):
            r.with_user(self.bob).action_cancel()

    def test_requester_needs_upload_permission_on_directory(self):
        with self.assertRaises(AccessError):
            self._request(directory=self.d2)              # alice 對 D2 沒權限
        with self.assertRaises(AccessError):
            self._request(requester=self.carol)           # carol 只讀

    def test_cannot_switch_to_foreign_directory(self):
        r = self._request()
        with self.assertRaises(AccessError):
            r.with_user(self.alice).write({'directory_id': self.d2.id})
        self.assertEqual(r.directory_id, self.d1)

    def test_upload_blocked_when_requester_lost_permission(self):
        r = self._request()
        self.g_full.sudo().write({'explicit_user_ids': [(3, self.alice.id)]})
        with self.assertRaises(AccessError):
            r.with_user(self.bob).action_fulfil(MARK + ' a.pdf', CONTENT)
        self.assertEqual(r.state, REQUEST_STATE_PENDING)

    def test_upload_blocked_when_directory_trashed(self):
        top = self._directory(MARK + ' 請求用', self.g_full, parent=self.d1)
        r = self._request(directory=top)
        top.with_user(self.alice).unlink()
        with self.assertRaises(UserError):
            r.with_user(self.bob).action_fulfil(MARK + ' a.pdf', CONTENT)

    def test_visibility(self):
        r = self._request()
        self.assertIn(r, self.Request.with_user(self.alice).search([]))
        self.assertIn(r, self.Request.with_user(self.bob).search([]))
        self.assertNotIn(r, self.Request.with_user(self.dave).search([]))
        self.assertNotIn(r, self.Request.with_user(self.carol).search([]))
        self.assertIn(r, self.Request.with_user(self.manager).search([]))
        with self.assertRaises(AccessError):
            r.with_user(self.dave).read(['name'])

    def test_cancel(self):
        r = self._request()
        r.with_user(self.alice).action_cancel()
        self.assertEqual(r.state, REQUEST_STATE_CANCEL)
        self.assertFalse(self._todo(r))
        with self.assertRaises(UserError):
            r.with_user(self.alice).action_cancel()

    def test_reassign_moves_activity(self):
        r = self._request()
        r.with_user(self.alice).write({'assignee_id': self.dave.id})
        todo = self._todo(r)
        self.assertEqual(len(todo), 1)
        self.assertEqual(todo.user_id, self.dave)

    def test_assignee_must_be_internal_user(self):
        portal = self.env['res.users'].create({
            'name': MARK + ' 外部', 'login': MARK + '_portal',
            'groups_id': [(6, 0, [self.env.ref('base.group_portal').id])]})
        with self.assertRaises(ValidationError):
            self._request(assignee=portal)

    def test_assignee_must_belong_to_company(self):
        outsider = self.env['res.users'].create({
            'name': MARK + ' 別家', 'login': MARK + '_c2', 'company_id': self.company2.id,
            'company_ids': [(6, 0, self.company2.ids)],
            'groups_id': [(6, 0, [self.env.ref('base.group_user').id])]})
        with self.assertRaises(ValidationError):
            self._request(assignee=outsider)

    def test_other_company_directory_rejected(self):
        try:
            self._request(directory=self.d_c2)
        except (AccessError, ValidationError, UserError):
            return
        self.fail('不同公司的資料夾不應該能建立請求')

    def test_other_company_request_invisible(self):
        self.dave.sudo().company_ids |= self.company2
        r = self.Request.sudo().create({
            'name': MARK + ' 二號公司', 'directory_id': self.d_c2.id, 'assignee_id': self.dave.id,
            'requester_id': self.alice.id, 'company_id': self.company2.id})
        self.assertNotIn(r, self.Request.with_user(self.alice).search([]))

    def test_overdue_filter(self):
        late = self._request(due_date=fields.Date.today() - timedelta(days=OVERDUE_DAYS))
        ok = self._request()
        self.assertTrue(late.is_overdue)
        self.assertFalse(ok.is_overdue)
        found = self.Request.with_user(self.alice).search([('is_overdue', '=', True)])
        self.assertIn(late, found)
        self.assertNotIn(ok, found)
        late.with_user(self.bob).action_fulfil(MARK + ' a.pdf', CONTENT)
        self.assertFalse(late.is_overdue)
