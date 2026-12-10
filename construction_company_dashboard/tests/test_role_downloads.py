# -*- coding: utf-8 -*-
"""後台角色帳號的下載入口與表單匯出（A2，2026-11-27：使用者明說「開」）。

沿用 test_role_accounts.RoleMatrixCase 的夾具（營造老闆 A、營造主管 A、監造老闆、監造主管；工程 P（A＋B 共用）、PA、PB…；
8 種營造廠層級單據 P 上 A、B 各一筆）。期望值都由測試獨立寫出，這裡鎖住：

1. 放行名單逐項對帳：六個下載精靈、精靈上的按鈕與五個匯出方法；只放「範圍合格的後台角色帳號」。
2. 下載精靈：角色帳號建得起來、改得動、刪不掉、只讀得到自己建的；營造廠主管、前台營造帳號、控台讀取帳號照舊建不起來。
   **其他精靈一律照舊拒建**（列舉 registry 全部暫存模型）。
3. 六個下載精靈的欄位沒有 related、沒有以 sudo 計算的欄位（有的話，填範圍外的 id 就讀得到別家的資料）。
4. 下載內容不超出本人讀得到的範圍：批次下載手選清單塞別家的日誌、照片下載勾選清單塞別家的照片，都只拿得到自己的。
5. 表單上的匯出：範圍外的單據、表單上沒有的樣板類型，在套印之前就拒；範圍內照常。
6. 找樣板：唯讀帳號讀不到 document.template，批次下載、竣工打包、自主檢查表都以 sudo 查樣板（只查樣板）；
   監造方後台人員照舊以本人身分查。
"""
import base64
import io
import zipfile
from unittest.mock import patch

from openpyxl import load_workbook

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.construction_company_dashboard.models import method_gate, rule_scope
from odoo.addons.construction_company_dashboard.models.method_gate import gate_verdict

from .test_role_accounts import MODULE, RoleMatrixCase
from .test_scope_rules import DENIED
from .switch_helpers import close_partner_defaults

# 六個下載入口用的精靈與預覽頁（測試獨立寫一份；與 rule_scope.ROLE_DOWNLOAD_TRANSIENT 逐項對帳）
EXPECT_DOWNLOAD_WIZARDS = {
    'batch.download.wizard', 'batch.download.preview', 'completion.package.wizard',
    'supervision.attachment.download.wizard', 'supervision.photo.download.wizard',
    'supervision.photo.download.preview',
}
# 放行的按鈕與匯出方法（測試獨立寫一份；與 method_gate.ROLE_DOWNLOAD_METHODS 逐項對帳）
EXPECT_DOWNLOAD_METHODS = {
    ('batch.download.wizard', 'action_preview'),
    ('batch.download.wizard', 'action_download'),
    ('batch.download.wizard', 'action_reset'),
    ('batch.download.preview', 'action_back'),
    ('completion.package.wizard', 'action_build'),
    ('completion.package.wizard', 'action_reset'),
    ('supervision.attachment.download.wizard', 'action_preview'),
    ('supervision.attachment.download.wizard', 'action_download'),
    ('supervision.photo.download.wizard', 'action_preview'),
    ('supervision.photo.download.wizard', 'action_download'),
    ('supervision.photo.download.wizard', 'action_clear_selection'),
    ('supervision.photo.download.wizard', 'action_reset'),
    ('supervision.photo.download.preview', 'action_back'),
    ('supervision.photo.download.preview', 'action_download'),
    ('ir.attachment', 'action_download_selected'),
    ('daily.log.sheet', 'action_export_daily_log_template'),
    ('reservation.notification.slip', 'action_export_slip_template'),
    ('general.self.inspection', 'action_export_inspection_form'),
    ('reservation.self.inspection', 'action_export_inspection_form'),
    ('supervision.test.record', 'action_export_test_template'),
}
# 帳號自助的四支精靈（rule_scope.SELF_SERVICE_TRANSIENT；測試獨立寫一份）
SELF_SERVICE_WIZARDS = {
    'auth_totp.wizard', 'res.users.identitycheck', 'res.users.apikeys.description', 'change.password.own',
}
# 仍然被擋的下載與匯出（抽幾個當反證：不在這次要開的範圍）
STILL_BLOCKED_DOWNLOADS = (
    ('supervision.photo', 'action_download'),                   # 照片表單的單張下載
    ('acceptance.final', 'action_export_acceptance_template'),  # 驗收紀錄匯出
    ('supervision.folder.upload.wizard', 'action_upload'),      # 上傳檔案（只會寫入）
)
MIN_OTHER_TRANSIENT_MODELS = 30     # 列舉「其他精靈」時至少要掃到這麼多個（防掃描器掃空）
# 表單匯出：方法 → (表單上的樣板類型, 表單上沒有的樣板類型)
EXPORTS = {
    'daily.log.sheet': ('action_export_daily_log_template', 'daily_log_c1', 'estimate_report'),
    'supervision.test.record': ('action_export_test_template', 'material_inspection_record', 'daily_log_1'),
}
GUARD_NOT_READABLE = '唯讀帳號只能匯出自己讀得到的'
GUARD_WRONG_TYPE = '表單上的文件'
EXPORT_SENTINEL = {'type': 'ir.actions.act_url', 'url': '/web/content/0?download=true', 'target': 'self'}


@tagged('post_install', '-at_install', MODULE)
class TestRoleDownloads(RoleMatrixCase):

    def _installed(self, pairs):
        return [(model, method) for model, method in sorted(pairs) if model in self.env]

    def _doc(self, model, company, project):
        """夾具裡 model 在 project 上、歸屬 company 的那一筆（meta：模型 → {id: (工程, 歸屬營造廠)}）。"""
        records = self.docs[(model, company)].filtered(lambda r: self.meta[model][r.id][0] == project)
        self.assertEqual(len(records), 1, f'夾具裡 {model}／{company.name}／{project.code} 應該剛好一筆')
        return records

    def _as(self, user, record):
        """以 user 的身分（帶它的允許公司）拿這筆紀錄。"""
        return record.with_env(self._env_of(user))

    # ── 1. 名單對帳、只放範圍合格的角色帳號 ─────────────────────────────────
    def test_lists_match(self):
        self.assertEqual(set(rule_scope.ROLE_DOWNLOAD_TRANSIENT), EXPECT_DOWNLOAD_WIZARDS)
        self.assertEqual(set(method_gate.ROLE_DOWNLOAD_METHODS), EXPECT_DOWNLOAD_METHODS)
        self.assertFalse(EXPECT_DOWNLOAD_WIZARDS & SELF_SERVICE_WIZARDS)
        self.assertEqual(set(rule_scope.SELF_SERVICE_TRANSIENT), SELF_SERVICE_WIZARDS)

    def test_download_methods_only_for_role_accounts(self):
        pairs = self._installed(EXPECT_DOWNLOAD_METHODS)
        self.assertGreaterEqual(len(pairs), 15, '前提：這些模型大多有裝')
        for model, method in pairs:
            self.assertTrue(callable(getattr(type(self.env[model]), method, None)), f'{model}.{method} 不存在')
            for user in self.roles:
                self.assertEqual(gate_verdict(self.env(user=user), model, method), [],
                                 f'{user.login}：{model}.{method} 要放行')
            for user in (self.mgr_a, self.portal_a, self.console):
                self.assertTrue(gate_verdict(self.env(user=user), model, method),
                                f'{user.login}：{model}.{method} 照舊被閘門擋（只放角色帳號）')
            self.assertEqual(gate_verdict(self.env(user=self.sup), model, method), [])
        for model, method in self._installed(STILL_BLOCKED_DOWNLOADS):
            self.assertTrue(callable(getattr(type(self.env[model]), method, None)), f'{model}.{method} 不存在')
            for user in self.roles:
                self.assertTrue(gate_verdict(self.env(user=user), model, method),
                                f'{user.login}：{model}.{method} 不在這次開的範圍，照舊被擋')

    def test_scope_not_ok_role_account_gets_nothing(self):
        """範圍不合格的角色帳號（設定不合法）：下載按鈕照擋、下載精靈照舊建不起來。"""
        self.env.registry.clear_cache()
        with patch.object(type(self.env['res.users']), '_dash_scope_ok', return_value=False):
            for model, method in self._installed(EXPECT_DOWNLOAD_METHODS):
                self.assertTrue(gate_verdict(self.env(user=self.cb), model, method), f'{model}.{method}')
            for model in sorted(EXPECT_DOWNLOAD_WIZARDS):
                if model in self.env:
                    self.assertEqual(self._env_of(self.cb)['ir.rule']._compute_domain(model, 'create'), DENIED, model)
        self.env.registry.clear_cache()

    # ── 2. 下載精靈建得起來；其他精靈照舊拒建 ───────────────────────────────
    def test_download_wizards_open_only_for_role_accounts(self):
        checked = 0
        for model in sorted(EXPECT_DOWNLOAD_WIZARDS):
            if model not in self.env:
                continue
            self.assertTrue(self.env[model]._transient, model)
            for user in self.roles:
                rule = self._env_of(user)['ir.rule']
                for mode in ('create', 'write'):
                    domain = rule._compute_domain(model, mode)
                    self.assertNotEqual(domain, DENIED, f'{user.login} × {model} × {mode}')
                    self.assertIn(('create_uid', '=', user.id), domain, f'{user.login} × {model} × {mode}：只限自己建的')
                self.assertEqual(rule._compute_domain(model, 'unlink'), DENIED, f'{user.login} × {model}：刪除不放')
                self.assertIn(('create_uid', '=', user.id), rule._compute_domain(model, 'read'),
                              f'{user.login} × {model}：只讀得到自己建的')
                checked += 1
            for user in (self.mgr_a, self.portal_a, self.console):
                for mode in ('create', 'write', 'unlink'):
                    self.assertEqual(self._env_of(user)['ir.rule']._compute_domain(model, mode), DENIED,
                                     f'{user.login} × {model} × {mode}：照舊拒')
        self.assertGreaterEqual(checked, 8, '至少文件批次下載、照片批次下載這兩支一定有裝')

    def test_every_other_wizard_stays_closed(self):
        """registry 裡其他所有暫存模型（含四支只會寫入的精靈）：四種角色帳號的建、寫、刪規則都是「一律拒絕」。"""
        close_partner_defaults(self.env)    # 表上替老闆主管開的功能會放行它的精靈（段 3 PARTNER_TRANSIENT），另見 test_partner_switch
        allowed = EXPECT_DOWNLOAD_WIZARDS | SELF_SERVICE_WIZARDS
        others = [name for name in sorted(self.env.registry)
                  if self.env[name]._transient and not self.env[name]._abstract and name not in allowed]
        self.assertGreaterEqual(len(others), MIN_OTHER_TRANSIENT_MODELS, '掃描器要真的掃到東西')
        self.assertIn('supervision.folder.upload.wizard', others)
        for user in self.roles:
            rule = self._env_of(user)['ir.rule']
            for name in others:
                for mode in ('create', 'write', 'unlink'):
                    self.assertEqual(rule._compute_domain(name, mode), DENIED, f'{user.login} × {name} × {mode}')

    def test_role_account_creates_its_own_wizard_and_cannot_touch_others(self):
        wizard_model = 'supervision.attachment.download.wizard'
        mine = self._env_of(self.cb)[wizard_model].create({'project_id': self.p_a.id})
        self.assertEqual(mine.create_uid, self.cb)
        mine.write({'include_source_docs': True})
        with self.assertRaises(AccessError):
            mine.unlink()
        other = self.env[wizard_model].with_user(self.sup).create({'project_id': self.p_a.id})
        self.assertFalse(self._env_of(self.cb)[wizard_model].search([('id', '=', other.id)]),
                         '別人建的精靈讀不到')
        # 營造廠主管照舊建不起來
        with self.assertRaises(AccessError):
            self._env_of(self.mgr_a)[wizard_model].create({'project_id': self.p_a.id})

    # ── 3. 精靈欄位沒有以 sudo 計算的路徑 ───────────────────────────────────
    def test_download_wizard_fields_are_not_computed_with_sudo(self):
        scanned = 0
        for model in sorted(EXPECT_DOWNLOAD_WIZARDS):
            if model not in self.env:
                continue
            for name, field in self.env[model]._fields.items():
                self.assertFalse(field.related, f'{model}.{name} 是 related 欄位（以 sudo 讀），不能留在下載精靈上')
                if field.compute:
                    self.assertFalse(field.compute_sudo, f'{model}.{name} 以 sudo 計算，不能留在下載精靈上')
                scanned += 1
        self.assertGreaterEqual(scanned, 40, f'掃描器至少要掃到 40 個欄位：{scanned}')

    # ── 4. 下載內容不超出本人讀得到的範圍 ───────────────────────────────────
    def test_batch_download_hand_picked_list_keeps_only_own_records(self):
        """營造老闆 A 把共用工程 P 上 A、B 兩家的日誌都塞進手選清單：拿得到的只有自己那一張，匯出檔也只有那一張。"""
        if 'batch.download.wizard' not in self.env:
            self.skipTest('construction_batch 沒裝')
        log_a = self._doc('daily.log.sheet', self.co_a, self.p_shared)
        log_b = self._doc('daily.log.sheet', self.co_b, self.p_shared)
        self.assertFalse(self._visible_ids(self.cb, 'daily.log.sheet', [('id', '=', log_b.id)]),
                         '前提：營造老闆 A 讀不到 B 的日誌')
        wizard = self._env_of(self.cb)['batch.download.wizard'].create({
            'download_type': 'daily_log', 'output_format': 'excel', 'project_id': self.p_shared.id,
            'daily_log_ids': [(6, 0, (log_a | log_b).ids)]})
        wizard.invalidate_recordset()
        self.assertEqual(wizard._get_records().ids, log_a.ids)
        wizard.action_download()
        self.assertTrue(wizard.result_file)
        sheet = load_workbook(io.BytesIO(base64.b64decode(wizard.result_file))).active
        dates = {str(cell.value)[:10] for row in sheet.iter_rows(min_row=2) for cell in row if cell.value}
        self.assertIn(str(log_a.log_date), dates, '自己那一張要在匯出檔裡')
        self.assertNotIn(str(log_b.log_date), dates, 'B 的日誌不可以出現在匯出檔裡')
        # 對照：監造方後台人員兩張都拿得到（放行沒有改到別人的行為）
        staff = self.env['batch.download.wizard'].with_user(self.sup).create({
            'download_type': 'daily_log', 'output_format': 'excel', 'project_id': self.p_shared.id,
            'daily_log_ids': [(6, 0, (log_a | log_b).ids)]})
        self.assertEqual(set(staff._get_records().ids), set((log_a | log_b).ids))

    def test_photo_download_selection_is_filtered_by_own_access(self):
        """照片批次下載的勾選清單：還沒存檔（畫面即時算張數與大小）時塞別家的照片，也只算自己讀得到的。"""
        photo_a = self._doc('supervision.photo', self.co_a, self.p_shared)
        photo_b = self._doc('supervision.photo', self.co_b, self.p_shared)
        Wizard = self._env_of(self.cb)['supervision.photo.download.wizard']
        draft = Wizard.new({'project_id': self.p_shared.id, 'selected_photo_ids': [(6, 0, (photo_a | photo_b).ids)]})
        self.assertEqual(draft._get_photos().ids, photo_a.ids)
        self.assertEqual(draft.photo_count, 1)
        only_other = Wizard.new({'project_id': self.p_shared.id, 'selected_photo_ids': [(6, 0, photo_b.ids)]})
        self.assertFalse(only_other._get_photos())
        self.assertEqual((only_other.photo_count, only_other.total_size), (0, 0))
        # 對照：監造方後台人員兩張都算
        staff = self.env['supervision.photo.download.wizard'].with_user(self.sup).new({
            'project_id': self.p_shared.id, 'selected_photo_ids': [(6, 0, (photo_a | photo_b).ids)]})
        self.assertEqual(staff.photo_count, 2)

    def test_completion_package_with_photos_builds_and_keeps_only_own_photos(self):
        """竣工打包勾「照片」：照片的附件沒有掛單據，核心只讓上傳的人讀——以本人身分讀會 AccessError、整包打不出來
        （A2 審查 F1：四個示範角色帳號在有照片的工程上全部失敗）。打得出來，而且共用工程 P 上只有自己營造廠那一張。"""
        if 'completion.package.wizard' not in self.env:
            self.skipTest('construction_batch 沒裝')
        photo_a = self._doc('supervision.photo', self.co_a, self.p_shared)
        photo_b = self._doc('supervision.photo', self.co_b, self.p_shared)
        only_photos = {'include_daily_logs': False, 'include_estimates': False, 'include_control_tables': False,
                       'include_inspection_forms': False, 'include_documents': False, 'include_photos': True}

        def photo_files(user):
            wizard = self._env_of(user)['completion.package.wizard'].create(dict(only_photos, project_id=self.p_shared.id))
            wizard.action_build()
            self.assertTrue(wizard.result_file, user.login)
            names = zipfile.ZipFile(io.BytesIO(base64.b64decode(wizard.result_file))).namelist()
            # 照片檔名是「日期_照片 id.副檔名」
            return {name.rsplit('/', 1)[-1].rsplit('.', 1)[0].rsplit('_', 1)[-1] for name in names
                    if name.lower().endswith(('.png', '.jpg', '.jpeg'))}

        self.assertEqual(photo_files(self.cb), {str(photo_a.id)})
        # 監造老闆看得到共用工程上兩家的照片
        self.assertEqual(photo_files(self.sb), {str(photo_a.id), str(photo_b.id)})

    # ── 5. 表單上的匯出：範圍外、表單上沒有的樣板類型，套印之前就拒 ─────────────
    def test_export_guard_rejects_before_rendering(self):
        for model, (method, allowed_type, foreign_type) in EXPORTS.items():
            mine = self._doc(model, self.co_a, self.p_shared)
            theirs = self._doc(model, self.co_b, self.p_shared)
            with patch.object(type(self.env[model]), '_export_document_template',
                              return_value=dict(EXPORT_SENTINEL)) as render:
                # 範圍外的單據
                with self.assertRaisesRegex(AccessError, GUARD_NOT_READABLE, msg=model):
                    getattr(self._as(self.cb, theirs).with_context(template_type=allowed_type), method)()
                # 表單上沒有的樣板類型
                with self.assertRaisesRegex(AccessError, GUARD_WRONG_TYPE, msg=model):
                    getattr(self._as(self.cb, mine).with_context(template_type=foreign_type), method)()
                render.assert_not_called()
                # 範圍內＋表單上的樣板類型：照常進到套印
                result = getattr(self._as(self.cb, mine).with_context(template_type=allowed_type), method)()
                self.assertEqual(result, EXPORT_SENTINEL, model)
                render.assert_called_once_with(allowed_type)
                # 監造方後台人員不受這兩道守衛影響（原本怎麼用就怎麼用）
                getattr(self._as(self.sup, theirs).with_context(template_type=foreign_type), method)()
                self.assertEqual(render.call_count, 2, model)

    def test_inspection_export_guard_rejects_before_rendering(self):
        model = 'general.self.inspection'
        mine = self._doc(model, self.co_a, self.p_shared)
        theirs = self._doc(model, self.co_b, self.p_shared)
        with patch.object(type(self.env[model]), 'render_inspection_form',
                          return_value=(b'docx', 'ROLE.docx')) as render:
            with self.assertRaisesRegex(AccessError, GUARD_NOT_READABLE):
                self._as(self.cb, theirs).action_export_inspection_form()
            render.assert_not_called()
            action = self._as(self.cb, mine).action_export_inspection_form()
            render.assert_called_once()
        self.assertEqual(action['type'], 'ir.actions.act_url')
        attachment = self.env['ir.attachment'].sudo().browse(int(action['url'].split('/')[3].split('?')[0]))
        # 匯出檔是本人擁有、不掛在單據上（單據上不留檔）
        self.assertEqual((attachment.create_uid, attachment.res_model, attachment.raw),
                         (self.cb, False, b'docx'))

    # ── 6. 找樣板：唯讀帳號以 sudo 查樣板，後台人員照舊以本人身分查 ─────────────
    def test_template_lookup_uses_sudo_only_for_readonly_accounts(self):
        self.assertTrue(self.env['document.template'].sudo().search([], limit=1), '前提：庫裡有樣板')
        # 只用電腦的營造廠主管一份樣板都讀不到（不 sudo 就找不到）。A3 起角色帳號讀得到一部分樣板（系統預設、自己範圍的），
        # 但匯出要找的樣板可能是他讀不到的（例：監造公司的公司樣板），所以找樣板的 sudo 對所有唯讀帳號都要留著
        try:
            visible = self._visible_ids(self.mgr_a, 'document.template')
        except AccessError:
            visible = set()         # 連讀取 ACL 都沒有：同樣是讀不到
        self.assertFalse(visible, '前提：營造廠主管讀不到任何樣板')
        seen = []

        def fake_lookup(template_self, template_type, project_id=None, company_id=None):
            seen.append((template_self.env.su, template_type, project_id))
            return template_self.browse()

        Template = type(self.env['document.template'])
        inspection = self._doc('general.self.inspection', self.co_a, self.p_shared)
        self.assertFalse(inspection.inspection_type_id.template_filename, '前提：這個檢查類型沒有上傳樣板')
        lookups = [
            ('自主檢查表', lambda user: self._as(user, inspection)._inspection_form_template()),
        ]
        if 'batch.download.wizard' in self.env:
            lookups += [
                ('批次下載', lambda user: self.env['batch.download.wizard'].with_user(user).new(
                    {'download_type': 'daily_log'})._get_template('daily_log_1', self.p_shared)),
                ('竣工打包', lambda user: self.env['completion.package.wizard'].with_user(user).new(
                    {'project_id': self.p_shared.id})._template('daily_log_1')),
            ]
        with patch.object(Template, 'get_template_for_report', fake_lookup):
            for label, call in lookups:
                # 營造老闆、監造老闆、營造廠主管都讀得到共用工程 P 上 A 的這張檢查；監造方後台人員當對照
                for user, expect_su in ((self.cb, True), (self.sb, True), (self.mgr_a, True), (self.sup, False)):
                    seen.clear()
                    with self.assertRaises(UserError, msg=f'{label} × {user.login}：樣板找不到要報錯'):
                        call(user)
                    self.assertEqual([su for su, _type, _project in seen], [expect_su], f'{label} × {user.login}')
                    self.assertEqual(seen[0][2], self.p_shared.id, f'{label}：條件帶這張單據的工程')
