# -*- coding: utf-8 -*-
"""權限開關表段 3b（2026-12-10）：別家公司的人（內部受限帳號：後台角色帳號、舊的營造廠主管）寫入時的兩道把關。

1. 改完還在範圍內：核心只在「改之前」查寫入規則，改之後不查——表上「改」開著的人，能把自己範圍內的單據改掛到
   別家的工程、別家的公司。寫完再查一次（check_access('write')），不在範圍內就整筆退回。
2. 寫進去的對象要看得到：指派待辦給誰、邀請誰、協作者、所屬公司、指到哪一筆待辦——核心都不檢查（審查筆記
   PARTNER_APP_todo.md §5、PARTNER_APP_doc_editor.md U1／U2、PARTNER_APP_mindmap.md U1）。寫進去的 id 必須是寫的人
   自己讀得到的（照他自己的範圍規則搜尋）；公司只能是自己的公司（營造方＝範圍公司、監造方＝監造公司），新增時沒填
   就帶自己的公司（核心預設是目前公司，營造方角色帳號的目前公司可能是監造公司）。
sudo 的內部動作不查（例：qy_todo 替別人開待辦時以 sudo 建，指派對象已在精靈上查過）；前台帳號不查（寫入走路由）。
"""
from odoo import api, models
from odoo.exceptions import AccessError

from .rule_scope import KIND_CONTRACTOR, KIND_SUPERVISION_ROLE, PARTNER_ATTACHMENT, SWITCH_WRITABLE

OWN_COMPANY = 'res.company'      # 特別的目標：只能是自己的公司
# 模型 → {欄位: 目標模型}。逐一對照審查筆記；欄位名稱讀過各模組原始碼。
PARTNER_REFS = {
    'mail.activity': {'user_id': 'res.users'},
    'calendar.event': {'user_id': 'res.users', 'partner_ids': 'res.partner'},
    'calendar.attendee': {'partner_id': 'res.partner'},
    'qy.todo.create.wizard': {'user_id': 'res.users'},
    'qy.todo.done.wizard': {'activity_id': 'mail.activity', 'project_id': 'project.project', 'task_id': 'project.task'},
    'qy.todo.postpone.wizard': {'activity_id': 'mail.activity'},
    'qy.todo.cancel.wizard': {'activity_id': 'mail.activity'},
    'doc.document': {'collaborator_ids': 'res.users', 'company_id': OWN_COMPANY},
    'qy.mindmap.workbook': {'project_id': 'project.project', 'company_id': OWN_COMPANY},
    'qy.mindmap.topic.link': {'task_id': 'project.task'},
    'payment.claim': {'company_id': OWN_COMPANY},
    # 試算表（審查筆記 PARTNER_APP_spreadsheet.md §4.2 C、E）：資料夾、模板、來源模板要是本人讀得到的（Many2one 的顯示名稱用 sudo，
    # 指到範圍外的 id 會讀回名稱；資料夾 display_name 走訪上層時遇到範圍外的會 AccessError 弄壞整個清單）；公司只能是自己的，
    # 新增沒填帶自己的公司（OCA 試算表的公司沒有預設值）；擁有者、可編輯／唯讀使用者限本人讀得到的人。
    'spreadsheet.spreadsheet': {
        'folder_id': 'spreadsheet.workspace.folder', 'source_template_id': 'spreadsheet.workspace.template',
        'company_id': OWN_COMPANY, 'owner_id': 'res.users', 'contributor_ids': 'res.users', 'reader_ids': 'res.users'},
    'spreadsheet.workspace.folder': {'parent_id': 'spreadsheet.workspace.folder', 'company_id': OWN_COMPANY},
    'spreadsheet.workspace.template': {'company_id': OWN_COMPANY},
    'spreadsheet.workspace.version.save': {'spreadsheet_id': 'spreadsheet.spreadsheet'},
    # 文件範本每家公司各一份（2026-12-11）：所屬公司只能是自己的、不可清成空白（空白＝全站共用）；
    # 簽約人、欄位、選項掛到哪一份由「改完還在範圍內」那道查（範本讀全部，看得到不代表能掛）
    'doc.template': {'company_id': OWN_COMPANY, 'source_template_id': 'doc.template'},
}
# 這些模型的公司不可清成空白（空白＝全站共用：資料夾與模板別家公司的人都看得到）
NO_BLANK_COMPANY = frozenset({
    'spreadsheet.spreadsheet', 'spreadsheet.workspace.folder', 'spreadsheet.workspace.template', 'doc.template'})
# 別家公司的人不可設的欄位：把試算表分享給「群組」（例：所有內部帳號）＝分享給全站所有公司的人，還可以給編輯權
NO_GROUP_SHARE_FIELDS = {
    'spreadsheet.spreadsheet': ('contributor_group_ids', 'reader_group_ids'),
}
X2M_LINK, X2M_SET = 4, 6
# 別家公司的人建、改行程時不寄邀請信（context no_mail_to_attendees，核心 calendar_attendee._send_mail_to_attendees）：
# 寄信要以本人身分讀邀請信範本（mail.template），範本不開給別家公司的人。被邀請的人在系統的行事曆照樣看得到。
NO_INVITATION_MAIL_MODELS = frozenset({'calendar.event', 'calendar.attendee'})


def referenced_ids(value):
    """欄位值裡指到的 id：many2one 的 id、x2many 的 link／set 指令（新建、更新由目標模型自己的規則管）。"""
    if isinstance(value, models.BaseModel):
        return list(value.ids)
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, int):
        return [value]
    ids = []
    if isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, int) and not isinstance(item, bool):
                ids.append(item)
            elif isinstance(item, (list, tuple)) and item:
                if item[0] == X2M_LINK and len(item) > 1:
                    ids.append(item[1])
                elif item[0] == X2M_SET and len(item) > 2:
                    ids.extend(item[2] or [])
    return ids


class Base(models.AbstractModel):
    _inherit = 'base'

    def _dash_partner_kind(self):
        """目前登入的是別家公司的人（內部受限帳號）就回 kind，其他（含 sudo、前台帳號）回 None。"""
        env = self.env
        if env.su or env.user.share:
            return None
        kind = env['ir.rule']._dash_kind_of(env.user)
        return kind if kind in (KIND_CONTRACTOR, KIND_SUPERVISION_ROLE) else None

    def _dash_own_companies(self, kind):
        account = self.env.user
        if kind == KIND_CONTRACTOR:
            return [account.sudo().dash_scope_company_id.id]
        return list(account._role_supervision_company_ids())

    def _dash_check_refs(self, vals, kind):
        for field in NO_GROUP_SHARE_FIELDS.get(self._name, ()):
            if field in vals and referenced_ids(vals[field]):
                raise AccessError(self.env._(
                    '權限開關表：「%(field)s」不能設定群組（等於分享給別家公司的人），請改選使用者。',
                    field=self._fields[field].string))
        for field, target in PARTNER_REFS[self._name].items():
            if field not in vals:
                continue
            ids = set(referenced_ids(vals[field]))
            if not ids and target == OWN_COMPANY and self._name in NO_BLANK_COMPANY:
                raise AccessError(self.env._('權限開關表：「%(field)s」不能清成空白。', field=self._fields[field].string))
            if not ids:
                continue
            if target == OWN_COMPANY:
                visible = ids <= set(self._dash_own_companies(kind))
            else:
                found = self.env[target].with_context(active_test=False).search_count([('id', 'in', list(ids))])
                visible = found == len(ids)
            if not visible:
                raise AccessError(self.env._(
                    '權限開關表：「%(field)s」只能填你看得到的對象（別家公司的資料不行）。',
                    field=self._fields[field].string))

    @api.model_create_multi
    def create(self, vals_list):
        refs = PARTNER_REFS.get(self._name)
        kind = self._dash_partner_kind() if refs else None
        if kind:
            own = self._dash_own_companies(kind)
            for vals in vals_list:
                for field, target in refs.items():
                    if target == OWN_COMPANY and not vals.get(field) and own:
                        # 沒填公司：帶目前公司（在自己的公司裡時），否則帶自己的第一家
                        vals[field] = self.env.company.id if self.env.company.id in own else own[0]
                self._dash_check_refs(vals, kind)
            if self._name in NO_INVITATION_MAIL_MODELS:
                return super(Base, self.with_context(no_mail_to_attendees=True)).create(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        # 附件（2026-12-11）：改完也要還是「自己的、不公開、掛在可寫的單據上」（rule_scope PARTNER_ATTACHMENT）
        post_check = self._name in SWITCH_WRITABLE or self._name == PARTNER_ATTACHMENT
        guarded = self._name in PARTNER_REFS or post_check
        kind = self._dash_partner_kind() if guarded and self else None
        if kind and self._name in PARTNER_REFS:
            self._dash_check_refs(vals, kind)
        records = self.with_context(no_mail_to_attendees=True) if kind and self._name in NO_INVITATION_MAIL_MODELS else self
        result = super(Base, records).write(vals)
        if kind and post_check:
            self.check_access('write')      # 改完還在自己的範圍內（核心只在改之前查）
            if self._name == PARTNER_ATTACHMENT:
                # 附件改完掛的那一筆也要「改」得動：核心 ir.attachment.write 只在 vals 同時有 res_model、res_id 時
                # 查新掛的單據（只改 res_id 就不查；2026-12-11 測試重現），這裡用核心同一支 check 照資料庫現值再查一次
                self.check('write')
        return result
