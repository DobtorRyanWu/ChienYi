# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""對外部聯絡人請求文件：連結、權杖、上傳規則（模型層）與公開路由（HTTP 層）"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from ..constants import (
    EXTERNAL_LINK_DAYS, EXTERNAL_MAX_FAILED_UPLOADS, EXTERNAL_TOKEN_LENGTH, PUBLIC_UPLOAD_ROUTE_MAX_BYTES,
    REQUEST_STATE_CANCEL, REQUEST_STATE_DONE, REQUEST_STATE_PENDING, THROTTLE_MAX_MISSES,
)
from ..controllers.public_upload import THROTTLE, MissThrottle, QyDmsExternalUpload
from ..models.qy_dms_file_request import sanitize_upload_name
from .common import MARK, QyDmsCommon

PLAIN = b'QYDMSX external upload'
SMALL_LIMIT_MB = 1            # dms 的上限設定只收整數 MB
OVER_LIMIT_BYTES = 1_200_000  # 比 1 MB 大一點
HTTP_OVER_LIMIT_BYTES = 3_000_000   # 超過上限加上表單額外空間
RANDOM_TOKEN = 'A' * EXTERNAL_TOKEN_LENGTH


class ExternalCommon(QyDmsCommon):

    @classmethod
    def _setup_external(cls):
        cls._setup_dms()
        cls.Request = cls.env['qy.dms.file.request']
        cls.partner = cls.env['res.partner'].create({'name': MARK + ' 外部公司', 'email': 'qydmsx_ext@example.com'})

    def _external(self, requester=None, directory=None, **extra):
        vals = {
            'name': MARK + ' 外部請求', 'directory_id': (directory or self.d1).id,
            'external_partner_id': self.partner.id,
        }
        vals.update(extra)
        return self.Request.with_user(requester or self.alice).create(vals)

    def _token(self, request):
        return request.sudo().access_token


@tagged('post_install', '-at_install')
class TestExternalRequest(ExternalCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_external()

    # ---- 建立與連結 ----
    def test_create_issues_link_without_sending_mail(self):
        r = self._external()
        token = self._token(r)
        self.assertEqual(len(token), EXTERNAL_TOKEN_LENGTH)
        self.assertEqual(r.state, REQUEST_STATE_PENDING)
        self.assertEqual(r.link_state, 'active')
        self.assertTrue(r.access_url.endswith('/qy/dms/request/' + token))
        delta = r.sudo().token_expiry - fields.Datetime.now()
        self.assertAlmostEqual(delta.total_seconds(), timedelta(days=EXTERNAL_LINK_DAYS).total_seconds(), delta=60)
        self.assertEqual(r.sudo().upload_attempts, 0)
        self.assertFalse(self.env['mail.mail'].sudo().search_count([('model', '=', r._name), ('res_id', '=', r.id)]),
                         '建立請求不可以自動寄信')
        self.assertFalse(self.env['mail.activity'].sudo().search_count(
            [('res_model', '=', r._name), ('res_id', '=', r.id)]), '外部請求沒有指派內部待辦')

    def test_tokens_are_unique_and_long(self):
        tokens = {self._token(self._external()) for _i in range(5)}
        self.assertEqual(len(tokens), 5)

    def test_assignee_or_partner_exactly_one(self):
        with self.assertRaises(ValidationError):
            self._external(assignee_id=self.bob.id)
        with self.assertRaises(ValidationError):
            self.Request.with_user(self.alice).create(
                {'name': MARK + ' 沒對象', 'directory_id': self.d1.id})

    def test_flow_fields_protected_from_rpc(self):
        r = self._external()
        for vals in ({'access_token': 'x' * EXTERNAL_TOKEN_LENGTH}, {'token_expiry': fields.Datetime.now()},
                     {'upload_attempts': -5}):
            with self.assertRaises(AccessError, msg=str(vals)):
                r.with_user(self.alice).write(vals)
        with self.assertRaises(AccessError):
            self._external(access_token=RANDOM_TOKEN)

    def test_token_field_hidden_from_non_document_users(self):
        """內部請求的被指派人（只有一般使用者群組）讀不到連結欄位"""
        plain = new_test_user(self.env, login=MARK + '_plain', groups='base.group_user')
        r = self.Request.with_user(self.alice).create({
            'name': MARK + ' 內部', 'directory_id': self.d1.id, 'assignee_id': plain.id})
        self.env.invalidate_all()
        with self.assertRaises(AccessError):
            r.with_user(plain).read(['access_token'])
        with self.assertRaises(AccessError):
            r.with_user(plain).read(['access_url'])
        self.assertTrue(r.with_user(plain).read(['name']))

    def test_requester_must_be_able_to_upload(self):
        with self.assertRaises(AccessError):
            self._external(requester=self.carol)

    def test_only_requester_manages_link(self):
        r = self._external()
        for user in (self.dave, self.carol, self.bob):
            with self.assertRaises(AccessError, msg=user.login):
                r.with_user(user).action_revoke_link()
            with self.assertRaises(AccessError, msg=user.login):
                r.with_user(user).action_generate_link()

    def test_changing_partner_replaces_link(self):
        r = self._external()
        old = self._token(r)
        other = self.env['res.partner'].create({'name': MARK + ' 另一家', 'email': 'qydmsx_other@example.com'})
        r.with_user(self.alice).write({'external_partner_id': other.id})
        self.assertNotEqual(self._token(r), old)
        self.assertFalse(self.Request.qy_find_by_token(old))
        self.assertEqual(self.Request.qy_find_by_token(self._token(r)), r)

    def test_regenerate_invalidates_old_token(self):
        r = self._external()
        old = self._token(r)
        r.with_user(self.alice).action_generate_link()
        self.assertFalse(self.Request.qy_find_by_token(old))
        self.assertEqual(self.Request.qy_find_by_token(self._token(r)), r)

    def test_revoke_then_token_dead_and_regenerate_works(self):
        r = self._external()
        token = self._token(r)
        r.with_user(self.alice).action_revoke_link()
        self.assertEqual(r.link_state, 'none')
        self.assertFalse(self.Request.qy_find_by_token(token))
        self.assertEqual(r.state, REQUEST_STATE_PENDING)
        r.with_user(self.alice).action_generate_link()
        self.assertEqual(self.Request.qy_find_by_token(self._token(r)), r)

    def test_generate_link_rejected_for_internal_request(self):
        r = self.Request.with_user(self.alice).create(
            {'name': MARK + ' 內部', 'directory_id': self.d1.id, 'assignee_id': self.bob.id})
        with self.assertRaises(UserError):
            r.with_user(self.alice).action_generate_link()

    # ---- 找請求：權杖驗證 ----
    def test_find_rejects_malformed_tokens_without_querying(self):
        bad = ['', 'x', RANDOM_TOKEN + 'A', 'A' * 5000, 'A' * 42 + '\x00', '中' * EXTERNAL_TOKEN_LENGTH,
               'A' * 42 + '/', 'A' * 42 + '%', "A" * 41 + "' ", None, 123, b'A' * EXTERNAL_TOKEN_LENGTH,
               'A' * 42 + '\n']
        with self.assertQueryCount(0):
            for token in bad:
                self.assertFalse(self.Request.qy_find_by_token(token), repr(token)[:30])

    def test_find_unknown_well_formed_token(self):
        self._external()
        self.assertFalse(self.Request.qy_find_by_token(RANDOM_TOKEN))

    def test_expired_token_dead(self):
        r = self._external()
        token = self._token(r)
        self.assertEqual(self.Request.qy_find_by_token(token), r)
        r.sudo().write({'token_expiry': fields.Datetime.now() - timedelta(seconds=1)})
        self.assertFalse(self.Request.qy_find_by_token(token))
        self.assertEqual(r.link_state, 'expired')

    def test_cancelled_request_token_dead(self):
        r = self._external()
        token = self._token(r)
        r.with_user(self.alice).action_cancel()
        self.assertEqual(r.state, REQUEST_STATE_CANCEL)
        self.assertFalse(self.Request.qy_find_by_token(token))

    def test_trashed_directory_kills_link(self):
        top = self._directory(MARK + ' 外部用', self.g_full, parent=self.d1)
        r = self._external(directory=top)
        token = self._token(r)
        self.assertEqual(self.Request.qy_find_by_token(token), r)
        top.with_user(self.alice).unlink()
        self.assertFalse(self.Request.qy_find_by_token(token))

    def test_trashed_parent_directory_kills_link(self):
        parent = self._directory(MARK + ' 上層', self.g_full, parent=self.d1)
        child = self._directory(MARK + ' 下層', self.g_full, parent=parent)
        r = self._external(directory=child)
        token = self._token(r)
        parent.with_user(self.alice).unlink()
        self.assertFalse(self.Request.qy_find_by_token(token))

    def test_requester_losing_permission_kills_link(self):
        r = self._external()
        token = self._token(r)
        self.g_full.sudo().write({'explicit_user_ids': [(3, self.alice.id)]})
        self.env.flush_all()
        self.assertFalse(self.Request.qy_find_by_token(token))

    # ---- 上傳 ----
    def test_submit_success_puts_file_in_request_folder_and_kills_link(self):
        r = self._external()
        token = self._token(r)
        ok, message = r.qy_submit_external(MARK + ' 登記證.pdf', PLAIN)
        self.assertTrue(ok, message)
        self.assertEqual(r.state, REQUEST_STATE_DONE)
        self.assertTrue(r.done_date)
        self.assertEqual(r.file_name, MARK + ' 登記證.pdf')
        self.assertEqual(r.sudo().file_id.directory_id, self.d1)
        self.assertFalse(r.sudo().access_token)
        self.assertFalse(self.Request.qy_find_by_token(token))

    def test_submit_twice_second_rejected(self):
        r = self._external()
        self.assertTrue(r.qy_submit_external('a.txt', PLAIN)[0])
        ok, _message = r.qy_submit_external('b.txt', PLAIN)
        self.assertFalse(ok)
        self.assertEqual(self.env['dms.file'].sudo().search_count(
            [('directory_id', '=', self.d1.id), ('name', 'in', ['a.txt', 'b.txt'])]), 1)

    def test_submit_after_cancel_or_expiry_rejected(self):
        r = self._external()
        r.sudo().write({'token_expiry': fields.Datetime.now() - timedelta(seconds=1)})
        self.assertFalse(r.qy_submit_external('a.txt', PLAIN)[0])
        self.assertFalse(r.sudo().file_id)

    def test_submit_notifies_requester(self):
        r = self._external()
        r.qy_submit_external(MARK + ' 通知.pdf', PLAIN)
        message = r.sudo().message_ids.filtered(lambda m: MARK + ' 通知.pdf' in (m.body or ''))
        self.assertTrue(message)
        self.assertIn(self.alice.partner_id, message.partner_ids)
        todo = self.env['mail.activity'].sudo().search([('res_model', '=', r._name), ('res_id', '=', r.id)])
        self.assertEqual(todo.user_id, self.alice, '發請求的人名下有待辦')

    def test_submit_sanitizes_name_and_ignores_path(self):
        r = self._external()
        ok, message = r.qy_submit_external('../../etc/pass\x00wd<>|.txt', PLAIN)
        self.assertTrue(ok, message)
        self.assertEqual(r.file_name, 'passwd___.txt')
        self.assertEqual(r.sudo().file_id.directory_id, self.d1)

    def test_sanitize_upload_name(self):
        cases = {
            'a.txt': 'a.txt', '..\\..\\win\\x.txt': 'x.txt', '/etc/passwd': 'passwd', '': '上傳檔案',
            '....': '上傳檔案', '\x00\x01': '上傳檔案', 'a‮b.txt': 'ab.txt', 'a:b?.txt': 'a_b_.txt',
            '  spaced name.pdf ': 'spaced name.pdf', None: '上傳檔案',
        }
        for raw, expected in cases.items():
            self.assertEqual(sanitize_upload_name(raw), expected, repr(raw))
        long_name = sanitize_upload_name('x' * 400 + '.pdf')
        self.assertEqual(len(long_name), 255)
        self.assertTrue(long_name.endswith('.pdf'))

    def test_submit_too_large_rejected_and_counted(self):
        self.env['ir.config_parameter'].sudo().set_param('dms.binary_max_size', str(SMALL_LIMIT_MB))
        r = self._external()
        ok, _message = r.qy_submit_external('big.txt', b'x' * OVER_LIMIT_BYTES)
        self.assertFalse(ok)
        self.assertEqual(r.sudo().upload_attempts, 1)
        self.assertEqual(r.state, REQUEST_STATE_PENDING)
        self.assertTrue(r.qy_submit_external('small.txt', PLAIN)[0])

    def test_upload_problem_checks_size_before_storing(self):
        """大小在寫進文件模組之前就先擋（不靠文件模組的限制補救）"""
        self.env['ir.config_parameter'].sudo().set_param('dms.binary_max_size', str(SMALL_LIMIT_MB))
        r = self._external()
        self.assertTrue(r._qy_upload_problem('a.txt', b'x' * OVER_LIMIT_BYTES))
        self.assertFalse(r._qy_upload_problem('a.txt', PLAIN))

    def test_submit_empty_and_bad_types_rejected(self):
        r = self._external()
        self.env['ir.config_parameter'].sudo().set_param('dms.forbidden_extensions', 'qyx')
        for name, content in (('a.txt', b''), ('a.qyx', PLAIN), ('a.EXE', PLAIN), ('page.html', PLAIN),
                              ('p.svg', PLAIN), ('trick.txt', b'<!DOCTYPE html><html><body>x</body></html>'),
                              ('trick2.txt', b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>')):
            ok, _message = r.qy_submit_external(name, content)
            self.assertFalse(ok, name)
        self.assertEqual(r.state, REQUEST_STATE_PENDING)
        self.assertFalse(r.sudo().file_id)

    def test_too_many_failed_uploads_revokes_link(self):
        r = self._external()
        token = self._token(r)
        for _i in range(EXTERNAL_MAX_FAILED_UPLOADS):
            self.assertFalse(r.qy_submit_external('a.txt', b'')[0])
        self.assertFalse(r.sudo().access_token)
        self.assertFalse(self.Request.qy_find_by_token(token))

    # ---- 寄信：按了才寄、寄出前可確認 ----
    def test_send_link_opens_composer_and_sends_only_after_confirm(self):
        r = self._external()
        action = r.with_user(self.alice).action_send_link()
        self.assertEqual(action['res_model'], 'mail.compose.message')
        self.assertEqual(action['context']['default_composition_mode'], 'comment')
        self.assertFalse(self.env['mail.mail'].sudo().search_count([('model', '=', r._name), ('res_id', '=', r.id)]))
        wizard = self.env['mail.compose.message'].with_user(self.alice).with_context(**action['context']).create({})
        self.assertIn(r.access_url, wizard.body)
        self.assertIn(self.partner, wizard.partner_ids)
        wizard._action_send_mail()
        # 信寄出後（測試裡立即送出並刪除）會留下一則寄給聯絡人的訊息，內文有連結
        sent = r.sudo().message_ids.filtered(lambda m: self.partner in m.partner_ids)
        self.assertTrue(sent)
        self.assertIn(self._token(r), sent[0].body)

    def test_send_link_needs_email_and_live_link(self):
        r = self._external()
        self.partner.write({'email': False})
        with self.assertRaises(UserError):
            r.with_user(self.alice).action_send_link()
        self.partner.write({'email': 'qydmsx_ext@example.com'})
        r.with_user(self.alice).action_revoke_link()
        with self.assertRaises(UserError):
            r.with_user(self.alice).action_send_link()

    def test_internal_flow_unchanged_cannot_use_external_request(self):
        """內部同事不能用「被指派人」的上傳路徑去傳外部請求"""
        r = self._external()
        with self.assertRaises(AccessError):
            r.with_user(self.bob).action_fulfil('x.pdf', b'abc')

    # ---- 限流 ----
    def test_miss_throttle(self):
        throttle = MissThrottle(window=10, limit=3, max_keys=2)
        for second in range(3):
            self.assertFalse(throttle.blocked('1.1.1.1', now=second))
            throttle.record_miss('1.1.1.1', now=second)
        self.assertTrue(throttle.blocked('1.1.1.1', now=3))
        self.assertFalse(throttle.blocked('2.2.2.2', now=3))
        self.assertFalse(throttle.blocked('1.1.1.1', now=13), '視窗過了就解除')
        for index in range(5):                         # 鍵太多時不會無限成長
            throttle.record_miss('k%d' % index, now=20)
        self.assertLessEqual(len(throttle._hits), 2)


@tagged('post_install', '-at_install')
class TestExternalUploadHttp(ExternalCommon, HttpCase):
    """公開路由：不登入直接打網址"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_external()

    def setUp(self):
        super().setUp()
        THROTTLE._hits.clear()
        self.addCleanup(THROTTLE._hits.clear)

    def _url(self, token, suffix=''):
        return '/qy/dms/request/%s%s' % (token, suffix)

    def _post(self, token, name='a.txt', content=PLAIN):
        return self.url_open(
            self._url(token, '/upload'), data={}, files={'file': (name, content, 'text/plain')})

    def test_route_declarations(self):
        routing = QyDmsExternalUpload.upload_submit.original_routing
        self.assertEqual(routing['auth'], 'public')
        self.assertIs(routing['readonly'], False, '要寫入：auth=public 預設是唯讀交易')
        self.assertEqual(routing['max_content_length'], PUBLIC_UPLOAD_ROUTE_MAX_BYTES)

    def test_get_page_shows_only_request_info(self):
        self._file(self.d1, MARK + ' 別人的檔案.txt')
        r = self._external(note='請附上最新版', due_date=fields.Date.today() + timedelta(days=3))
        response = self.url_open(self._url(self._token(r)))
        self.assertEqual(response.status_code, 200)
        self.assertIn(r.name, response.text)
        self.assertIn('請附上最新版', response.text)
        for secret in (self.d1.name, MARK + ' 別人的檔案', self.alice.name, 'directory', 'folder'):
            self.assertNotIn(secret, response.text, secret)
        self.assertIn('no-store', response.headers.get('Cache-Control', ''))

    def test_bad_tokens_are_404_never_500(self):
        self._external()
        for token in (RANDOM_TOKEN, 'short', 'A' * 5000, 'A' * 42 + '%00', '%E4%B8%AD' * 20, 'A' * 42 + '%2F',
                      'A' * 42 + '%27', 'A' * 42 + '%0A'):
            for suffix in ('', '/upload'):
                if suffix:
                    response = self.url_open(self._url(token, suffix), files={'file': ('a.txt', PLAIN, 'text/plain')})
                else:
                    response = self.url_open(self._url(token))
                self.assertEqual(response.status_code, 404, (token[:20], suffix))

    def test_upload_success_then_link_is_dead(self):
        r = self._external()
        token = self._token(r)
        response = self._post(token, MARK + ' 外部.pdf')
        self.assertEqual(response.status_code, 200)
        self.assertIn('已收到', response.text)
        self.env.invalidate_all()
        self.assertEqual(r.state, REQUEST_STATE_DONE)
        self.assertEqual(r.sudo().file_id.directory_id, self.d1)
        self.assertEqual(self.url_open(self._url(token)).status_code, 404)
        again = self._post(token, 'b.txt')
        self.assertEqual(again.status_code, 404)

    def test_upload_too_large_gets_413_without_storing(self):
        self.env['ir.config_parameter'].sudo().set_param('dms.binary_max_size', str(SMALL_LIMIT_MB))
        r = self._external()
        token = self._token(r)
        response = self._post(token, 'big.txt', b'x' * HTTP_OVER_LIMIT_BYTES)
        self.assertEqual(response.status_code, 413)
        self.env.invalidate_all()
        self.assertEqual(r.state, REQUEST_STATE_PENDING)
        self.assertFalse(r.sudo().file_id)
        self.assertEqual(r.sudo().upload_attempts, 1, '被拒絕的上傳要計數（回應不能丟例外，才存得進去）')

    def test_upload_forbidden_type_gets_400(self):
        r = self._external()
        response = self._post(self._token(r), 'run.exe')
        self.assertEqual(response.status_code, 400)
        self.assertIn('不能上傳', response.text)
        self.env.invalidate_all()
        self.assertEqual(r.sudo().upload_attempts, 1)

    def test_upload_without_file_gets_400(self):
        r = self._external()
        token = self._token(r)
        response = self.url_open(self._url(token, '/upload'), data={'x': 'y'})
        self.assertEqual(response.status_code, 400)

    def test_expired_cancelled_revoked_trashed_all_404(self):
        for label in ('expired', 'cancelled', 'revoked', 'trashed'):
            directory = self._directory(MARK + ' http ' + label, self.g_full, parent=self.d1)
            r = self._external(directory=directory)
            token = self._token(r)
            self.assertEqual(self.url_open(self._url(token)).status_code, 200, label)
            if label == 'expired':
                r.sudo().write({'token_expiry': fields.Datetime.now() - timedelta(seconds=1)})
            elif label == 'cancelled':
                r.with_user(self.alice).action_cancel()
            elif label == 'revoked':
                r.with_user(self.alice).action_revoke_link()
            else:
                directory.with_user(self.alice).unlink()
            self.assertEqual(self.url_open(self._url(token)).status_code, 404, label)

    def test_repeated_wrong_tokens_get_throttled(self):
        self._external()
        statuses = [self.url_open(self._url(RANDOM_TOKEN)).status_code for _i in range(THROTTLE_MAX_MISSES + 3)]
        self.assertEqual(statuses[0], 404)
        self.assertEqual(statuses[-1], 429)
        # 被限流的來源連有效連結也暫時打不開（只是暫時；視窗過了就恢復）
