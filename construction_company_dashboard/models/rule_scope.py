# -*- coding: utf-8 -*-
"""營造方與控台讀取帳號的讀取範圍與拒寫（合約 §0b-1、§3.2–§3.4）。

單一程式點：覆寫 ir.rule._compute_domain，白名單、預設拒絕。

* 其他使用者（監造方、一般前台、管理者、超級使用者）：**直接回傳核心的值**，與原本完全相同。
* 營造方（res.users._dash_is_contractor_side()）：
  - 讀：營造廠層級 AND 營造條件；工程層級 AND 工程條件；自主檢查樣板 AND 樣板條件；個資收窄 AND 收窄條件；
        框架照舊原樣；其他 → 拒（[('id', '=', 0)]）。範圍不合格（見 res.users._dash_scope_ok）
        → 框架以外只剩本人的使用者與聯絡人（合約 §0b-16），其餘全拒。
  - 寫、建、刪：只放「框架的使用者自有狀態模型」，其他全拒。
  - 受邀協作（dobtor 線上文件，合約 §0b-29）：範圍合格時讀得到協作者含自己的那幾份（前台帳號也寫得到）；建、刪照拒；
    dobtor 範本照核心值讀（受邀文件開檔要用）。
* 控台讀取（group_console_reader）：讀只放框架照舊＋本人的使用者與聯絡人（合約 §0b-28）；寫建刪同上。同時是營造方時以控台讀取為準（較嚴）。
* 後台角色帳號（S1，2026-11-10；res.users._is_role_account()）：營造方角色帳號帶營造方標記，kind 照舊是 'contractor'；
  其餘角色帳號（監造方，以及組合不合法的）kind＝'supervision_role'。**有任何角色群組就絕不會是 None**——
  組合不合法、範圍不合格（見 _dash_scope_ok）只會讓 _dash_scope_ok() 為 False（框架以外只剩本人）。
  讀取：工程條件 _dash_project_condition（營造方＝營造廠含範圍公司；監造方＝工程公司在監造公司內；主管再 AND
  參與成員、工程本身另排除未開始／終止；老闆不加狀態條件）；另外多看四類（ROLE_PROJECT_LEVEL、ROLE_ESTIMATE_CHILD、
  ROLE_COST_ANALYSIS）；多營造廠共用的工程，即時損益、損益支出、成本分析不給營造方看。寫建刪照舊全拒。
  2026-11-26 起後台分段開到和代操作員同一套選單（A1＝現場資料）：新開的模型一律放「角色帳號專屬」的分類
  （ROLE_PROJECT_LEVEL、ROLE_CONTRACTOR_LEVEL_LINES、ROLE_OWN_COMPANY_LEVEL、ROLE_REFERENCE_READ、
  ROLE_REFERENCE_BY_ALLOWED_COMPANY），
  不放進前台營造帳號、營造廠主管共用的分類——那兩種帳號的範圍不變。
* 判定一律用 env.user（sudo 也不跳過；sudo 本來就不走規則，核心各檢查點在 env.su 時不呼叫本方法的結果）。
* 暫存模型（wizard）：只讀得到自己建的；建、寫、刪只放帳號自助白名單 SELF_SERVICE_TRANSIENT（合約 §0b-24）。
  11-06 抗辯實打：精靈的 related／compute 欄位以 sudo 計算（核心預設），呼叫端把範圍外 id 填進精靈就讀得到
  別家的契約金額、估驗單價；精靈的動作方法也常以 sudo 寫業務資料（資料夾上傳精靈改掛附件）——
  「wizard 不存業務資料、動作寫業務模型仍會被擋」的前提不成立，所以把建立精靈的能力拿掉。抽象模型照舊（沒有資料表）。
* 框架照舊類裡再收窄四件事（合約 §0b-24、§0b-25；兩種受限帳號都適用，見 _dash_framework_extra）：
  公開頻道（channel_type='channel'）與其成員讀不到也改不了、內部備註讀不到、共用篩選只能建寫刪自己的。

「核心的值」：_inherits 父模型（例 project.project → mail.alias）的規則也用核心值，
不套本覆寫——否則父模型落在「其他」類被拒，會連帶把子模型整個拒掉。
做法是帶一個 context 旗標呼叫 super，並把旗標加進快取鍵（_compute_domain_keys）。
旗標的值是本模組自己的物件、以 is 比對：RPC／前台送來的 context 只能是 JSON／XML-RPC 值，
永遠等不到這個物件——若用真假值判定，任何人在 context 帶上這個鍵就跳過整個範圍規則
（2026-11-06 實測：營造廠主管帶 {dash_scope_core_parent: True} 讀到全庫估驗 113 筆，正常 58 筆）。
"""
from odoo import api, fields, models, tools
from odoo.exceptions import AccessError
from odoo.osv import expression
from odoo.tools import config
from odoo.tools.safe_eval import safe_eval

from odoo.addons.construction_supervision_base.models.res_users import ROLE_LEVEL_BOSS, ROLE_LEVEL_MANAGER

# 本規則拒絕時回傳的條件（合約 §3.2 字面）
DENY_DOMAIN = (('id', '=', 0),)

# 呼叫核心時的 context 旗標：遞迴進 _inherits 父模型時直接用核心值。
# 只認 CORE_PARENT_TOKEN 這個物件本身（見檔頭）；外部送來的任何值都不算。
CORE_PARENT_CTX = 'dash_scope_core_parent'


class _CoreParentToken:
    """本模組內部呼叫核心規則的憑證（不可序列化成 RPC 值，外部偽造不了）。"""
    __slots__ = ()

    def __repr__(self):
        return '<dash_scope_core_parent token>'


CORE_PARENT_TOKEN = _CoreParentToken()

# 營造廠層級：模型 → 所屬工程欄位（本模型上的路徑）。
# 條件＝contractor_company_id 是我的範圍公司 且 所屬工程的營造廠含我的範圍公司（合約 §3.2）。
# 欄位逐一讀模型確認：日誌的 project_id 是 related（supervision_project_id），預約式缺失／自主檢查的
# project_id 是 stored related（slip_id.project_id），其餘是一般 Many2one。
CONTRACTOR_LEVEL = {
    'daily.log.sheet': 'supervision_project_id',
    'supervision.photo': 'project_id',
    'general.defect.improvement': 'project_id',
    'reservation.defect.improvement': 'project_id',
    'supervision.test.record': 'project_id',
    'general.self.inspection': 'project_id',
    'reservation.self.inspection': 'project_id',
    'payment.estimate': 'project_id',
}

# 營造廠層級的明細：不加欄位、走父單路徑（合約 §3.2、§3.5）。模型 → (父單欄位, 父單模型)
# 子表看得到 ⇔ 父單看得到，不會比父單寬。前台營造帳號有這些子表的讀取 ACL、會以本人身分
# 讀到（例：自主檢查列表的檢查項目數、日誌表單的材料累計），不列進來會被當「其他」靜默讀成空的
# （線 A2，合約 §3.6；父單欄位逐一讀模型確認）。
CONTRACTOR_LEVEL_LINES = {
    'daily.log.line': ('sheet_id', 'daily.log.sheet'),
    'payment.estimate.line': ('estimate_id', 'payment.estimate'),
    'daily.log.material': ('daily_log_id', 'daily.log.sheet'),
    'daily.log.weather': ('sheet_id', 'daily.log.sheet'),
    'daily.log.specific.item': ('daily_log_id', 'daily.log.sheet'),
    'daily.log.man.machine.detail': ('daily_log_id', 'daily.log.sheet'),
    'general.self.inspection.item': ('inspection_id', 'general.self.inspection'),
    'general.self.inspection.measure.line': ('inspection_id', 'general.self.inspection'),
    'reservation.self.inspection.item': ('inspection_id', 'reservation.self.inspection'),
    'reservation.self.inspection.measure.line': ('inspection_id', 'reservation.self.inspection'),
    'payment.estimate.extra.line': ('estimate_id', 'payment.estimate'),
}

# 工程層級：模型 → 所屬工程欄位路徑（None＝本身就是工程）。
# 條件＝所屬工程的營造廠含我的範圍公司（合約 §3.2；§13-2 契約工項、通報單歸這類）。
PROJECT_LEVEL = {
    'project.project': None,
    'project.task': 'project_id',
    'progress.schedule': 'project_id',
    'progress.schedule.line': 'schedule_id.project_id',
    'construction.weekly.schedule': 'supervision_project_id',
    'construction.weekly.schedule.line': 'schedule_id.supervision_project_id',
    'supervision.test.task.statistics': 'project_id',
    'reservation.notification.slip': 'project_id',
    'reservation.notification.slip.line': 'slip_id.project_id',
    'reservation.notification.slip.suspension': 'slip_id.project_id',
    'supervision.project.suspension': 'project_id',   # 2026-12-20 工程停工紀錄
    # 合約 §0b-6：都掛在工程底下，營造廠是契約當事人、前台本來就給成員看
    'supervision.folder': 'project_id',
    'supervision.test.standard': 'project_id',
    'contract.change.order': 'project_id',
    # 合約 §0b-10：前台工程文件（附件掛在文件上，來源單據讀不到就下載不到）
    'supervision.document': 'project_id',
    # 合約 §0b-20：檢試驗預警（單一工程頁「檢試驗」區塊以本人身分數未處理預警；歸「其他」時整塊無權限）
    'supervision.test.warning': 'project_id',
    # 送審管制（construction_review，選裝；淞源 C5，2026-11-12）：管的是承包商自己要提送的計畫書與期限
    # （淞源技師：「契約規定下禮拜一要送施工計畫，希望一進系統就看到」），期限待辦要列得出來
    'supervision.plan.control': 'project_id',
    # 材料設備送審（construction_review，選裝）：使用者 2026-11-28 定「營造廠主管＋前台營造帳號一起開」，照計畫書送審
    # 同一套。舊系統沒有監造／營造之分，工程成員都看得到送審管制。A1 原本只開給角色帳號（ROLE_PROJECT_LEVEL）
    'supervision.review.application': 'project_id',
}

# 自主檢查樣板（線 G；真瀏覽器實證：營造方前台老闆開有草稿自主檢查的工程首頁，模板以本人身分讀
# `inspection_type_id.name` → 403）。樣板不是營造廠的資料，看得到的是：全域樣板（project_id 空白）、
# 可見工程的樣板（樣板所屬工程的營造廠含範圍公司）、可見工程的自主檢查用到的樣板（檢查的 inspection_type_id
# 沒限制工程，樣板也可能被改到別的工程，只看樣板的 project_id 會漏）。別的工程專屬的樣板看不到。
# 樣板的明細（項目、段落、檢查時機、量測區塊）跟著樣板。模型 → 到樣板的路徑前綴（欄位逐一讀模型確認：
# construction_quality/models/self_inspection_type.py、self_inspection_measure.py 的 type_id）。
INSPECTION_TEMPLATE_LEVEL = {
    'self.inspection.type': '',
    'self.inspection.type.item': 'type_id.',
    'self.inspection.type.stage': 'type_id.',
    'self.inspection.type.timing': 'type_id.',
    'self.inspection.type.measure': 'type_id.',
}

# 個資收窄（依公司）：只看 company_id 是我的範圍公司的。
# hr.employee：沒有 HR 群組的帳號讀它時，核心改查 hr.employee.public（hr_employee.py _search），
# 兩者要同一個條件，否則 search_count 會從 public 漏出來。
NARROW_BY_COMPANY = frozenset({
    'hr.employee.public',
    'hr.employee',
    'hr.department',
    'resource.resource',
})
# 公司自有的行政資料（construction_office，選裝；淞源 C10，2026-11-12）：模型 → 到工程的欄位。
# 這類資料屬於「所屬公司」（company_id），不是工程上每一方都能看：營造方只看 company_id＝範圍公司的，
# 監造方角色帳號只看監造公司的；同一個工程上另一方的公文看不到（要給外人看走參觀帳號逐份指定）。
# 後台主管（角色帳號 manager 層級）再限參與的工程，與工程條件的主管那一段相同：被加入、而且不是未開始／終止；
# 沒掛工程的公司共通資料主管看不到。見 _dash_company_owned_condition。
COMPANY_OWNED_LEVEL = {
    'construction.official.doc': 'project_id',
    'construction.calendar.event': 'project_id',
}
# 其中「屬於某個人」的資料：模型 → 那個人的欄位。主管被指定負責的事項一定看得到，
# 不管有沒有掛工程、是不是那個工程的成員（淞源 C7：行事曆的權責人）。所屬公司的條件照樣要符合。
COMPANY_OWNED_PERSONAL = {
    'construction.calendar.event': 'responsible_user_id',
}
# 個資收窄（聯絡人、使用者）：自己＋自己範圍公司（合約 §13-3；細節見 _dash_scope_read_domain）
NARROW_USERS = 'res.users'
NARROW_PARTNERS = 'res.partner'
# 範圍不合格（見 res.users._dash_scope_ok）時仍讀得到的「本人」資料（合約 §0b-16）：
# 只有自己的使用者與聯絡人。登入（核心第一次登入以本人身分讀 tz：odoo/addons/base/models/res_users.py
# _login 的 `not user.tz or not user.login_date`）、頭像選單、偏好設定、啟用兩步驟驗證都以本人身分讀它們；
# 拒掉就連登入都 403，「請啟用兩步驟驗證」的提示永遠看不到（線 C、D 真瀏覽器實測）。
SELF_ONLY_WHEN_BLOCKED = frozenset({NARROW_USERS, NARROW_PARTNERS})

# 受邀協作（合約 §0b-29，使用者 11-06 決定「營造方可讀寫受邀文件」）：dobtor 線上文件的原設計是
# 營造廠／業主代表以協作者身分跨公司讀寫「受邀的文件」（dobtor_doc_editor/security/doc_security.xml
# rule_doc_document_portal 與其 lock-in 測試）。營造方（範圍合格）只讀、寫得到協作者含自己的文件，
# 建、刪照拒；條件與核心值取且（核心另有群組規則與 ACL：營造廠主管沒有 dobtor 群組，ACL 就擋掉）。
# 範圍不合格的營造方與控台讀取帳號照拒（合約 §1-7）。誰能被加為協作者由監造方決定：
# collaborator_ids 是前台帳號寫不動的欄位（dobtor_doc_editor PORTAL_PROTECTED_FIELDS）。
# **寫只給前台帳號（share）**：dobtor 擋「前台寫不動的欄位」只看 share（doc_document.py write），
# 主要公司是營造廠的內部帳號（§0b-5）若帶 dobtor 編輯者群組，寫得動協作者、別名運算式、綁定對象——
# 11-06 第二輪抗辯 skeptic B F2／red-team B 實測。使用者決定的是「前台營造廠帳號可被邀請讀寫」，內部營造方只讀。
# 模型 → 協作者欄位
INVITED_COLLAB = {
    'doc.document': 'collaborator_ids',
}
# 受邀文件開得起來要讀的範本資料（編輯器開檔 /dobtor_doc/load 讀 template_id.field_aliases、name；
# /dobtor_doc/template_fields/* 讀欄位、簽核人、選項）。dobtor 對範本沒有任何規則、前台群組只有讀取 ACL，
# 18.0 的前台協作者本來就讀得到全部範本（空白表單設計，不是工程資料）；範圍合格的營造方照核心值讀，寫照拒。
# 11-06 第二輪抗辯 skeptic B F1：沒有這一條，營造方打不開任何帶範本的受邀文件（自動建立的文件全都帶範本）。
INVITED_COLLAB_SUPPORT_READ = frozenset({
    'doc.template',
    'doc.template.field',
    'doc.template.field.option',
    'doc.template.signer',
})

# 框架照舊：web 介面要用的，讀取不加條件（照核心原本的規則與各模型自己的存取檢查）。
# 只列「後台／前台介面會以使用者身分讀」且「本身有自己的範圍規則或不含業務資料」的模型。
FRAMEWORK_READ = frozenset({
    # 介面骨架與設定
    'ir.ui.menu', 'ir.ui.view', 'ir.model', 'ir.actions.report', 'report.paperformat',
    'ir.filters', 'ir.embedded.actions',
    # 附件、訊息：核心依來源單據的存取權判定（ir_attachment.py check、mail_message.py _search）
    'ir.attachment', 'mail.message', 'mail.notification',
    'discuss.channel', 'discuss.channel.member',
    'bus.bus', 'bus.presence',
    # 參照資料
    'res.lang', 'res.currency', 'res.currency.rate', 'res.country', 'res.country.state',
    'res.company', 'uom.uom', 'uom.category',
    # 使用者自己的設定與裝置、金鑰、兩步驟驗證（核心規則限本人）
    'res.users.settings', 'res.users.settings.volumes',
    'res.users.apikeys', 'res.device', 'res.device.log', 'auth_totp.device',
})

# 框架的使用者自有狀態模型：核心以使用者身分寫這些（上線狀態、對話、已讀、篩選），
# 寫建刪照核心原本的規則（合約 §3.3；odoo/addons/bus/models/ir_websocket.py:124-130、
# bus_presence.py:93-104）。其餘一律拒寫。
USER_OWNED_STATE = frozenset({
    'bus.presence',
    'discuss.channel',
    'discuss.channel.member',
    'mail.message',
    'mail.notification',
    'res.users.settings',
    'res.users.settings.volumes',
    'ir.filters',
})

# 受限帳號仍可建立／修改的暫存模型：帳號自助（合約 §0b-24；登入、偏好設定、啟用兩步驟驗證要用）。
# 其餘精靈一律拒建拒寫。前台的照片下載精靈（supervision.photo.download.wizard／.preview，前台閱覽者群組有 ACL）
# 不放：construction_portal/controllers 沒有任何路由建它們（只在後台表單使用），前台帳號又進不了後台。
SELF_SERVICE_TRANSIENT = frozenset({
    'auth_totp.wizard',                 # 我的偏好 →「啟用兩步驟驗證」（auth_totp action_totp_enable_wizard）
    'res.users.identitycheck',          # 改敏感設定前的密碼確認（核心 @check_identity：啟用 TOTP、新增金鑰）
    'res.users.apikeys.description',    # 我的偏好 →「新增 API 金鑰」（控台讀取帳號要在這裡建金鑰）
    'change.password.own',              # 我的偏好 →「變更密碼」
})
# 範圍合格的後台角色帳號另外可以建立、修改的暫存模型（A2，2026-11-27，使用者明說開下載入口）：六個下載入口的精靈與預覽頁。
# 放得進來的條件（逐一讀過原始碼）：只把「本人讀得到的資料」打包——取件都用呼叫者自己的 env（search 或本人勾選的清單），
# 沒有 related／compute_sudo 欄位（11-06 抗辯：精靈的 related 欄位以 sudo 算，填範圍外的 id 就讀得到別家的資料；
# tests/test_role_downloads.py 掃這六個模型的欄位鎖住）。讀取照舊只看得到自己建的；刪除不放（過期的由系統清）。
# 營造廠主管、控台讀取、前台營造帳號照舊拒；會寫入業務資料的精靈（上傳檔案、批次上傳照片、從價格庫匯入工項、開參觀帳號）
# 絕不可以加進來。
ROLE_DOWNLOAD_TRANSIENT = frozenset({
    'batch.download.wizard',                    # 批次下載（三個選單同一支；construction_batch，選裝）
    'batch.download.preview',                   # 批次下載的預覽頁
    'completion.package.wizard',                # 竣工打包（construction_batch）
    'supervision.attachment.download.wizard',   # 文件批次下載（construction_supervision_base）
    'supervision.photo.download.wizard',        # 照片批次下載（construction_photo）
    'supervision.photo.download.preview',       # 照片批次下載的預覽頁
})
ROLE_DOWNLOAD_TRANSIENT_MODES = ('create', 'write')

# 框架照舊類的收窄（模型 → 讀取條件／寫建刪條件；條件與核心值取且）。
# 公開頻道：千溢／監造方內部在用（#general 等），使用者 11-06 決定營造方與控台讀取帳號看不到、也改不了（§0b-25）；
#   私訊（chat）與群組對話（group）照舊。成員紀錄跟著頻道走（否則讀得到公開頻道的成員名單）。
# 內部備註（記錄備註）：Odoo 18 的「記錄備註」是 message_type='comment'＋內部子類型（mail.mt_note，internal=True），
#   回覆內部備註的郵件帶 is_internal（mail/models/mail_thread.py:1822-1826）。追蹤紀錄與系統通知
#   （_message_log／message_notify：message_type 'notification'／'user_notification'，也帶 is_internal）照舊看得到。
# 共用篩選：核心規則准內部帳號建寫刪「全體」篩選（user_id 空白，ir_filters_employee_rule），會套到監造方的清單上；
#   受限帳號只准動自己的。
# 內部備註的附件（fix1-B，審查 red-team F2 high）：核心只依「附件掛的單據」判斷讀取權，內部備註讀不到、它的附件卻讀得到
#   （search、read raw/datas、/web/content、chatter 附件欄都是）。受限的內部帳號只看得到：二進位欄位附件（res_field）、
#   沒有任何訊息引用的附件（單據本身的附件），或至少被一則「不是內部備註」的訊息引用（同一份 NOT_INTERNAL_NOTE 判準）。
#   前台帳號（share）不套：核心對非內部帳號的附件讀取本來就另外擋（ir_attachment check）。
CHANNEL_TYPE_PUBLIC = 'channel'
DISCUSS_CHANNEL_MODEL = 'discuss.channel'
# 意見回饋（construction_helpdesk，dev 才有裝；S2 fix2-W，使用者 11-11）：監造方角色帳號照同方別的舊前台帳號——
# 讀得到自己建的客服單、建單要選的類別與發生功能（設定資料，照核心值）。ORM／RPC 寫入照舊全拒；寫入例外有三個、都只限本人的單
# （S2 fix3-5 更正「唯一」的說法）：前台建單（以 sudo 建本人的單）、在自己的單上留言、驗證（問題已解決／仍有問題），
# 見 construction_helpdesk models/service_ticket.py _role_feedback_allowed。「只限本人的單」就是這裡的 ROLE_FEEDBACK_OWN：
# 留言與驗證都先以本人權限讀單。讀取權（ACL）見 res_users_guard._dash_sync_feedback_acl。
ROLE_FEEDBACK_OWN = 'construction.service.ticket'
ROLE_FEEDBACK_REFERENCE = frozenset({'construction.service.category', 'construction.functional.module'})
# OdooBot 的聯絡人（核心 base 資料；見 _dash_with_odoobot）
ODOOBOT_PARTNER_XMLID = 'base.partner_root'
INTERNAL_NOTE_KEPT_TYPES = ('notification', 'user_notification')
NOT_PUBLIC_CHANNEL = (('channel_type', '!=', CHANNEL_TYPE_PUBLIC),)
NOT_PUBLIC_CHANNEL_MEMBER = (('channel_id.channel_type', '!=', CHANNEL_TYPE_PUBLIC),)
# 不是內部備註：追蹤／系統通知類型，或（不帶 is_internal 且子類型不是內部的）
NOT_INTERNAL_NOTE = (
    '|', ('message_type', 'in', INTERNAL_NOTE_KEPT_TYPES),
    '&', ('is_internal', '=', False), '|', ('subtype_id', '=', False), ('subtype_id.internal', '=', False),
)

# ── 後台角色帳號（S1）才讀得到的四類（前台營造帳號、營造廠主管、控台讀取照舊落在「其他」＝拒）──────────
# 工程層級：模型 → 到工程的欄位路徑（欄位逐一讀模型確認：construction_contract_change/models/contract_change_order_line.py
# change_order_id；construction_general/models/general_progress_report.py report_id、general_realtime_profit.py profit_id）
ROLE_PROJECT_LEVEL = {
    'contract.change.order.line': 'change_order_id.project_id',
    'general.progress.report': 'project_id',
    'general.progress.report.line': 'report_id.project_id',
    'general.realtime.profit': 'project_id',
    'general.realtime.profit.cost': 'profit_id.project_id',
    # A1（2026-11-26，使用者決定：老闆、主管的電腦帳號後台開到和代操作員同一套選單，全部唯讀）。
    # 現場資料裡掛在工程底下、沒有營造廠歸屬的（欄位逐一讀模型確認：construction_daily_log/models/contract_material.py
    # project_id；construction_review/models/review_application.py project_id；construction_supervision_base 的工程成員
    # project_id；construction_test 的檢驗頻率條件 standard_id → 檢試驗項目的 project_id；construction_equipment 的
    # 人機項目主檔 project_id）。同一工程的各營造廠看到同一批（與契約工項、通報單相同）。材料送審 2026-11-28 搬到 PROJECT_LEVEL。
    # 人機項目主檔：使用者 2026-11-28 定「照舊系統全開」——舊系統一個工程一家承包商、成員都看整個工程的累積；
    # dev 170 個工程沒有一個填兩家承包，A1 原本「多營造廠共用的工程不給營造方看」只是預防，拿掉
    'construction.contract.material': 'project_id',
    'supervision.project.member': 'project_id',
    'supervision.test.frequency.condition': 'standard_id.project_id',
    'daily.log.man.machine': 'project_id',
    # A3（2026-11-27）：設定類清單裡掛在工程底下的——缺失編號前綴（一個工程一筆，只有前綴字串）、
    # 檢試驗項目自訂公式的變數（檢試驗項目表單上的明細；欄位逐一讀模型確認：construction_quality/models/
    # defect_improvement_prefix_config.py project_id；construction_test/models/test_formula_variable.py standard_id）
    'defect.improvement.prefix.config': 'project_id',
    'supervision.test.formula.variable': 'standard_id.project_id',
    # 參觀帳號的授權表（construction_office，選裝）：A3 原本只給監造方；使用者 2026-11-28 定放寬，營造方也照工程範圍看
    # （含監造方開給業主的帳號——授權表沒有「哪一家開的」）
    'construction.visit.grant': 'project_id',
}
# 營造廠層級單據的明細裡只開給角色帳號的（A1）：模型 → (父單欄位, 父單模型)。跟著父單走（條件同 CONTRACTOR_LEVEL_LINES：
# 營造方＝父單歸屬是範圍公司，監造方＝父單所屬工程在範圍內）。不放進 CONTRACTOR_LEVEL_LINES：那一張同時管前台營造帳號與
# 只用電腦的營造廠主管，放進去它們會跟著讀得到。
ROLE_CONTRACTOR_LEVEL_LINES = {
    'supervision.test.record.value': ('record_id', 'supervision.test.record'),
}
# 公司層級、不掛工程的資料，只開給角色帳號（A1）：模型 → 公司欄位。老闆主管都看得到自己公司的
# （A1／A3 原本只給老闆；使用者 2026-11-28 定放寬給主管——這幾種都沒有工程欄位，主管看到的是全公司的）。
# 營造方只看範圍公司的——允許公司裡有所承攬工程的監造公司，照一般公司規則會連監造公司的一起讀到；監造方只看監造公司的。
ROLE_OWN_COMPANY_LEVEL = {
    'construction.external.tender': 'company_id',
    # A3（2026-11-27）：價格庫（construction_price_library，選裝）。項目上的建議單價是公司各工程的契約單價算的，
    # 來源上的工程名稱與代號是存好的字（不經工程的讀取權）——放寬給主管後，主管看得到沒被加入的工程的價格。
    # 欄位逐一讀模型確認：分類、項目、來源各有 company_id（來源的是 stored related）；變更歷史沒有，走項目的公司
    'price.library.category': 'company_id',
    'price.library.item': 'company_id',
    'price.library.item.source': 'company_id',
    'price.library.item.history': 'item_id.company_id',
}
# 沒有公司、沒有業務內容的全域參考資料（名稱、代碼、顏色、順序），只開給角色帳號（A1）：照核心值讀。
# 照片畫面的分類與標籤（清單的標籤、篩選、照片地圖都以本人身分讀它們）；照片數是以看的人的權限現算的。
# A2：文件分類（名稱、代碼、上下層；沒有公司也沒有工程）——竣工打包用分類名稱當資料夾名、文件批次下載的分類篩選欄位
# 都以本人身分讀它。
ROLE_REFERENCE_READ = frozenset({'supervision.photo.category', 'supervision.photo.tag',
                                 'supervision.document.category'})
# 有公司欄位、但只是名稱清單的參考資料，只開給角色帳號（A1）：模型 → 公司欄位。看得到「沒有公司的」與「公司在自己允許公司內的」。
# 人員機具設定（construction_equipment，選裝）：人機紀錄的顯示名稱以本人身分讀它的名稱，讀不到整張表單開不起來
# （真瀏覽器實測）。營造方看得到的人機紀錄掛在監造公司的工程上、用的是監造公司建的名稱，所以這裡照允許公司
# （含所承攬工程的監造公司），不是只看範圍公司；裡面只有名稱、代碼、類別、說明，沒有單價（單價在人機項目主檔上）。
ROLE_REFERENCE_BY_ALLOWED_COMPANY = {
    'personnel.type': 'company_id',
}
# 「其他」類裡只開給監造方角色帳號、而且只讀的（S2，2026-11-11）：舊的前台監造老闆／主管在手機看得到水位監測，
# 角色帳號照同方別也要看得到；手機頁以 sudo 讀，這裡讓後台範圍與手機一致（手機看得到的不比後台寬）。
# 營造方（含營造方角色帳號）照舊落在「其他」＝拒。模型 → 到工程的欄位（construction_water_level：裝置的 project_id 是實體欄位，
# 量測值的 project_id 是 related store）。
ROLE_SUPERVISION_ONLY_PROJECT_LEVEL = {
    'water.level.device': 'project_id',
    'water.level.reading': 'project_id',
}
# A3（2026-11-27）：文件樣板（construction_template）。只開給角色帳號，看得到的是：
#   系統預設的（所有公司共用的版面）；自己範圍內工程的專屬樣板（主管限被加入的工程）；
#   自己公司的公司層級樣板（營造方＝範圍公司、監造方＝監造公司）。A3 原本公司層級只給老闆，
#   使用者 2026-11-28 定放寬給主管。
# 營造方的允許公司含所承攬工程的監造公司，照一般公司規則會讀到監造公司的樣板檔，所以這裡自己收窄。
# 條件與核心值取且：核心另有「只看目前公司」的群組規則，實際看得到的不會比這裡寬。
# 匯出時找樣板不靠這一條（construction_template 的 _export_template_model 對唯讀帳號以 sudo 查）：
# 營造廠主管、控台讀取帳號仍讀不到樣板，那個 sudo 不可以因為「角色帳號現在讀得到了」而拿掉。
ROLE_DOCUMENT_TEMPLATE_MODEL = 'document.template'
# A3：有「全域可用」旗標與公司欄位的參考資料，只開給角色帳號：模型 → (全域旗標欄位, 公司欄位)。
# 看得到全域可用的、與自己公司的（營造方＝範圍公司、監造方＝監造公司）。公式範本只有公式文字與變數，沒有單價與個資。
ROLE_GLOBAL_OR_OWN_COMPANY = {
    'supervision.test.formula.template': ('is_global', 'company_id'),
    'supervision.test.formula.template.variable': ('template_id.is_global', 'template_id.company_id'),
}
# 營造方只看「只有一家營造廠（就是自己）」的工程的那幾個（預設決定：多營造廠共用的工程，損益與成本不給營造方看）。
# 人機項目主檔 A1 也在這裡（另有「來源明細都要是自己的」一條），使用者 2026-11-28 定照舊系統全開，兩條都拿掉
ROLE_SINGLE_CONTRACTOR_ONLY = frozenset({'general.realtime.profit', 'general.realtime.profit.cost'})
# 估驗的子資料：模型 → (到估驗的欄位, 到工程的欄位)。營造方再經由估驗的營造廠歸屬篩選（＋只有一家營造廠）
ROLE_ESTIMATE_CHILD = {
    'profit.loss.entry': ('estimate_id', 'project_id'),
}
# 成本分析（construction_cost_analysis，選裝）：模型 → (到來源工程的欄位路徑, 到公司的欄位路徑)。
# 營造方：要有來源工程、在範圍內、只有一家營造廠；監造老闆另外看得到沒有工程的（限監造公司）；監造主管只看範圍內的
ROLE_COST_ANALYSIS = {
    'cost.analysis': ('source_project_id', 'company_id'),
    'cost.analysis.line': ('planning_id.source_project_id', 'planning_id.company_id'),
}

# 權限開關表段 3（2026-12-10）：表上替別家公司的人（後台角色帳號、舊的營造廠主管）開了增改刪時，寫得到的只有這幾類——
# 讀取範圍本身就是「工程／營造廠／公司歸屬」的表，寫入範圍＝讀取範圍。參考資料（全域樣板、分類、標籤、人員機具設定、
# 公式範本、文件樣板）、聯絡人與帳號、框架模型、受邀協作不在這裡：它們的讀取範圍含全站共用的，照讀取範圍放寫入會改到
# 別人的（表上那幾列本來就鎖住：access_features.partner_cap，這裡再擋一次）。
# 段 3b：表上開了「查」才有的讀取範圍——原本對別家公司的人一律拒的功能（使用者 12-10「大家都要能增刪改查」的五項、
# 「水位也是大家都可以查」）。只給內部受限帳號（後台角色帳號、舊的營造廠主管）；前台帳號照舊（它們的讀取走另一套）。
# 模型 → 型態：
#   ('contractor', 到工程的欄位)：營造廠層級（營造方＝歸屬是範圍公司而且工程含範圍公司；監造方＝工程在範圍內）
#   ('company', 到工程的欄位, 公司欄位)：自己公司的（營造方＝範圍公司、監造方＝監造公司）而且工程在範圍內
#   ('project', 到工程的欄位)：工程在範圍內
#   ('line', 父單欄位, 父單模型)：跟著父單
#   ('own', 使用者欄位)：自己的
#   ('mine', 使用者欄位, 到工程的欄位, 公司欄位)：自己的，或自己公司的而且工程在範圍內（沒掛工程的只有自己的）
#   ('own_any', (使用者欄位, …))：任一欄是自己
#   ('all',)：照核心值（全站共用的參考資料；一定列在 SWITCH_READ_ONLY）
#   ('custom', 名稱)：_dash_switch_custom_<名稱>(prefix, user, kind)
# 欄位逐一讀模型確認：construction_payment payment_claim.py（project_id、company_id＝請款公司）、work_acceptance.py
# （project_id、contractor_company_id；明細 acceptance_id）；water_level 裝置 project_id、量測值 project_id（related store）。
SWITCH_SHAPE_CONTRACTOR, SWITCH_SHAPE_COMPANY, SWITCH_SHAPE_PROJECT = 'contractor', 'company', 'project'
SWITCH_SHAPE_LINE, SWITCH_SHAPE_OWN, SWITCH_SHAPE_MINE = 'line', 'own', 'mine'
SWITCH_SHAPE_OWN_ANY, SWITCH_SHAPE_ALL, SWITCH_SHAPE_CUSTOM = 'own_any', 'all', 'custom'
SWITCH_READ = {
    'payment.claim': (SWITCH_SHAPE_COMPANY, 'project_id', 'company_id'),
    'work.acceptance': (SWITCH_SHAPE_CONTRACTOR, 'project_id'),
    'work.acceptance.line': (SWITCH_SHAPE_LINE, 'acceptance_id', 'work.acceptance'),
    # 水位：監造方角色帳號本來就讀得到這兩個（ROLE_SUPERVISION_ONLY_PROJECT_LEVEL，先比對到）；這裡補營造方與舊的營造廠主管
    'water.level.device': (SWITCH_SHAPE_PROJECT, 'project_id'),
    'water.level.reading': (SWITCH_SHAPE_PROJECT, 'project_id'),
    # 心智圖（3rd-party qy_mindmap：活頁簿 user_id 預設建立者、company_id、project_id；工作表 workbook_id；主題對任務
    # sheet_id）。公司欄位使用者改得到，所以只拿來收窄（AND 工程在範圍內），不單獨放行；審查筆記 PARTNER_APP_mindmap.md
    'qy.mindmap.workbook': (SWITCH_SHAPE_MINE, 'user_id', 'project_id', 'company_id'),
    'qy.mindmap.sheet': (SWITCH_SHAPE_LINE, 'workbook_id', 'qy.mindmap.workbook'),
    'qy.mindmap.topic.link': (SWITCH_SHAPE_LINE, 'sheet_id', 'qy.mindmap.sheet'),
    # 待辦與行事曆（qy_todo、qy_todo_office、核心 calendar；審查筆記 PARTNER_APP_todo.md）。核心 calendar 對內部帳號
    # 是全開的（calendar_event_rule_employee＝(1=1)、出席者全開），所以這裡一定要收窄：計畫寫的「只看到自己的和被邀請的」。
    'mail.activity': (SWITCH_SHAPE_OWN_ANY, ('user_id', 'create_uid')),
    'qy.todo.inbox': (SWITCH_SHAPE_OWN, 'user_id'),
    'qy.todo.log': (SWITCH_SHAPE_OWN, 'user_id'),
    'qy.todo.postpone.log': (SWITCH_SHAPE_OWN, 'user_id'),
    'qy.weekly.report': (SWITCH_SHAPE_OWN, 'user_id'),
    'qy.weekly.report.line': (SWITCH_SHAPE_LINE, 'report_id', 'qy.weekly.report'),
    'calendar.event': (SWITCH_SHAPE_CUSTOM, 'calendar_event'),
    'calendar.attendee': (SWITCH_SHAPE_CUSTOM, 'calendar_attendee'),
    'calendar.recurrence': (SWITCH_SHAPE_LINE, 'base_event_id', 'calendar.event'),
    'calendar.filters': (SWITCH_SHAPE_OWN, 'user_id'),
    'calendar.alarm': (SWITCH_SHAPE_ALL,),
    'calendar.event.type': (SWITCH_SHAPE_ALL,),
    'mail.activity.type': (SWITCH_SHAPE_ALL,),
    # 文件編輯器（dobtor_doc_editor；審查筆記 PARTNER_APP_doc_editor.md）：自己建的、被邀請協作的、自己公司的。
    # 範本（含簽約人、欄位、選項）讀全部（空白表單設計；跨公司受邀協作要讀得到文件用的那份）；2026-12-11 起範本有「所屬公司」
    # （使用者：每家公司各一份、誰能改照權限開關表），增改刪只限自己公司的那一份（SWITCH_WRITE_SPEC），全站共用的照舊只能查。
    # 匯出紀錄、遙測不開（照舊拒）。
    'doc.document': (SWITCH_SHAPE_CUSTOM, 'doc_document'),
    'doc.template': (SWITCH_SHAPE_ALL,),
    'doc.template.field': (SWITCH_SHAPE_ALL,),
    'doc.template.field.option': (SWITCH_SHAPE_ALL,),
    'doc.template.signer': (SWITCH_SHAPE_ALL,),
    # 試算表（spreadsheet_oca＋spreadsheet_workspace；審查筆記 PARTNER_APP_spreadsheet.md §1）。
    # 試算表：自己建的、被點名分享的（使用者層級）、自己公司的（再 AND 核心的擁有者／分享規則）；公司空白、只靠群組分享的
    # 別人的不給。資料夾、模板：只給自己公司的（公司空白＝全站共用，不給）。版本：跟著試算表看得到。
    # 不放：spreadsheet.oca.revision（協作操作列：ACL 全開、無記錄規則，內容＝整份試算表；改由 spreadsheet_workspace 在
    # 檢查權限之後用 sudo 讀寫）、標籤、儀表板系列、匯入／加入試算表的精靈。
    'spreadsheet.spreadsheet': (SWITCH_SHAPE_CUSTOM, 'spreadsheet'),
    'spreadsheet.workspace.folder': (SWITCH_SHAPE_CUSTOM, 'workspace_company'),
    'spreadsheet.workspace.template': (SWITCH_SHAPE_CUSTOM, 'workspace_company'),
    'spreadsheet.workspace.version': (SWITCH_SHAPE_CUSTOM, 'workspace_version'),
}
# 型態不是 all、但仍只能查的（版本列一律由程式以 sudo 建立，使用者只讀）
SWITCH_READ_ONLY_EXTRA = frozenset({'spreadsheet.workspace.version',
                                    # 待辦的完成紀錄、延期紀錄：qy_todo 對一般使用者只給讀（紀錄由 sudo 建）
                                    'qy.todo.log', 'qy.todo.postpone.log'})
# 只能查、增改刪照舊拒的（全站共用的參考資料）
# 讀全部、但寫只限自己公司那一份的（文件範本每家公司各一份，2026-12-11；寫入範圍見 SWITCH_WRITE_SPEC）
SWITCH_READ_ALL_WRITE_OWN = frozenset({
    'doc.template', 'doc.template.signer', 'doc.template.field', 'doc.template.field.option'})
SWITCH_READ_ONLY = frozenset(model for model, spec in SWITCH_READ.items() if spec[0] == SWITCH_SHAPE_ALL) \
    - SWITCH_READ_ALL_WRITE_OWN | SWITCH_READ_ONLY_EXTRA
# 寫入範圍和讀取範圍不同的：行事曆只有主辦人改得到（被邀請的只看得到；回覆邀請改的是自己那一筆出席者）
SWITCH_WRITE_SPEC = {
    # 行程只有主辦人能改。被邀請的人回覆不了邀請（核心改出席者、回覆時的留言都要行程的「改」）：放寬「改」的話，
    # 核心的待辦、追蹤者、留言都拿它當通行證（段 3 審查第 2 輪），所以不放寬，列為已知限制（HANDOFF 段 3）
    'calendar.event': (SWITCH_SHAPE_OWN, 'user_id'),
    'calendar.attendee': (SWITCH_SHAPE_CUSTOM, 'calendar_attendee_write'),
    'calendar.recurrence': (SWITCH_SHAPE_OWN, 'base_event_id.user_id'),
    'mail.activity': (SWITCH_SHAPE_OWN_ANY, ('user_id', 'create_uid')),
    # 試算表照 OCA 的分享規則：改＝擁有者或可編輯的人；建、刪＝擁有者；唯讀分享的人只能看（審查 r4）
    'spreadsheet.spreadsheet': (SWITCH_SHAPE_OWN, 'owner_id'),
    ('spreadsheet.spreadsheet', 'write'): (SWITCH_SHAPE_CUSTOM, 'spreadsheet_write'),
    # 工項（2026-12-11，使用者「開，本來就要可以新增工項」）：建＝自己範圍內的工程；改、刪只限自己建的。
    # 契約工項沒有欄位層級的保護（單價、數量會流進估驗計價），站主匯入的工項別家公司的人不能動；心智圖同步改的是自己建的那些。
    ('project.task', 'write'): (SWITCH_SHAPE_CUSTOM, 'task_own_in_scope'),
    ('project.task', 'unlink'): (SWITCH_SHAPE_CUSTOM, 'task_own_in_scope'),
    # 文件範本：只限自己公司的那一份（所屬公司＝自己的公司；空白＝全站共用，不給）；簽約人、欄位、選項跟著所屬範本
    'doc.template': (SWITCH_SHAPE_CUSTOM, 'doc_template_own'),
    'doc.template.signer': (SWITCH_SHAPE_CUSTOM, 'doc_template_line_own'),
    'doc.template.field': (SWITCH_SHAPE_CUSTOM, 'doc_template_line_own'),
    'doc.template.field.option': (SWITCH_SHAPE_CUSTOM, 'doc_template_option_own'),
}
# 2026-12-11（使用者問心智圖「同步到工程」要不要開，答「開，本來就要可以新增工項」）：表上「工項」的增、改有開時，
# 別家公司的人寫這些模型的條件＝全域規則（多公司隔離）AND 開關表的範圍，核心的群組規則不算。原因：核心給一般內部帳號
# （沒有「專案使用者」群組，別家公司的帳號不帶）的工項寫入規則只有 project_todo 的「只能動自己的私人任務（不掛工程）」，
# 和「工程在自己範圍內」恆相斥——不換的話表上的勾等於沒作用。讀取照舊（核心規則 AND 範圍）。
SWITCH_REPLACES_GROUP_RULES = frozenset({'project.task'})
# 別家公司的人可以建、寫的暫存精靈 → 要表上哪個功能的「查」（精靈裡真正的讀寫照常經過開關表與範圍規則）。
# 指到哪一筆待辦、指派給誰，由 partner_guard 檢查寫進去的 id 本人讀得到（精靈的 related 欄位是 sudo 算的）。
# 2026-12-11（使用者對已知限制 4、5 的回覆「解決既有問題」）：別家公司的人建、改、刪附件。
# 只能動自己建的、不公開的附件；掛的單據只能是「表上可寫的模型」（SWITCH_WRITABLE）或不掛單據（上傳後再交給方法處理，
# 例如試算表匯入 xlsx）。掛的那一筆單據要「改」得動，由核心 ir.attachment.check 查（建、改、刪都查掛的單據的 write，
# 改的時候連新掛的單據一起查）；改完還要符合這個條件由 partner_guard 再查一次（例如不能事後改成公開）。
# 用到的地方：試算表匯入 xlsx、插圖片（/web/binary/upload_attachment＋generate_access_token），
# 文件表單上的匯出 PDF／DOCX（建附件掛在文件上）。讀取照舊（FRAMEWORK_READ：核心依掛的單據判定）。
PARTNER_ATTACHMENT = 'ir.attachment'

PARTNER_TRANSIENT = {
    'qy.todo.create.wizard': 'b.todo',
    'qy.todo.done.wizard': 'b.todo',
    'qy.todo.postpone.wizard': 'b.todo',
    'qy.todo.cancel.wizard': 'b.todo',
    'calendar.popover.delete.wizard': 'b.todo',
    # 試算表「存成版本」小視窗（沒有 sudo 欄位；指到哪份試算表由 partner_guard 檢查本人讀得到）
    'spreadsheet.workspace.version.save': 'b.spreadsheet',
}
SWITCH_WRITABLE = frozenset().union(
    CONTRACTOR_LEVEL, CONTRACTOR_LEVEL_LINES, PROJECT_LEVEL, COMPANY_OWNED_LEVEL, ROLE_PROJECT_LEVEL,
    ROLE_CONTRACTOR_LEVEL_LINES, ROLE_OWN_COMPANY_LEVEL, ROLE_ESTIMATE_CHILD, ROLE_COST_ANALYSIS,
    ROLE_SUPERVISION_ONLY_PROJECT_LEVEL, {ROLE_FEEDBACK_OWN}, SWITCH_READ) - SWITCH_READ_ONLY
SWITCH_MODEL = 'construction.access.switch'

# _dash_scope_kind() 的值
KIND_CONSOLE = 'console'
KIND_CONTRACTOR = 'contractor'
KIND_SUPERVISION_ROLE = 'supervision_role'
# 主管看不到的工程狀態（與前台成員規則相同：construction_supervision_base portal 規則 state not in draft/terminated）
MANAGER_EXCLUDED_PROJECT_STATES = ('draft', 'terminated')

# 附件 → 引用它的訊息（restricted_mail.py 在 ir.attachment 上加的反向欄位，同一張 message_attachment_rel）
ATTACHMENT_MESSAGES_FIELD = 'dash_message_ids'
NOT_ONLY_ON_INTERNAL_NOTES = (
    '|', '|',
    ('res_field', '!=', False),
    (ATTACHMENT_MESSAGES_FIELD, '=', False),
    (ATTACHMENT_MESSAGES_FIELD, 'any', list(NOT_INTERNAL_NOTE)),
)

# 拒絕時附在 AccessError 訊息後的說明（使用者看得到為什麼被擋）
DENY_NOTE_CONTRACTOR = '公司儀表板範圍規則：營造方帳號只讀得到自己範圍公司的資料，且不能寫、建、刪業務資料。'
DENY_NOTE_CONSOLE = '公司儀表板範圍規則：控台讀取帳號只能呼叫控台取資料方法，不能直接讀寫業務資料。'
DENY_NOTE_ROLE = '公司儀表板範圍規則：後台角色帳號只讀得到自己工程的資料，不能寫、建、刪。'


class IrRule(models.Model):
    _inherit = 'ir.rule'

    def _compute_domain_keys(self):
        # 旗標進快取鍵：帶旗標（核心值）與不帶旗標（本覆寫的值）分開快取
        return super()._compute_domain_keys() + [CORE_PARENT_CTX]

    def _compute_domain_context_values(self):
        # 快取鍵只放「是不是本模組的憑證」：呼叫端送來的任意值（dict 不可雜湊、各種真值）不進快取鍵，
        # 否則 dict 會讓快取查詢報錯、各種值各佔一格快取
        for key, value in zip(self._compute_domain_keys(), super()._compute_domain_context_values()):
            yield (value is CORE_PARENT_TOKEN) if key == CORE_PARENT_CTX else value

    @api.model
    def _dash_scope_kind(self):
        """'console'／'contractor'／'supervision_role'／None（不受本規則影響）。判定用 env.user，不因 env.su 跳過。"""
        return self._dash_kind_of(self.env.user)

    @api.model
    def _dash_kind_of(self, user):
        """某帳號的 kind：不是受限帳號（res.users._dash_is_restricted()，全系統唯一一份）回 None；
        受限帳號依序是控台讀取、營造方（含營造方角色帳號）、其餘＝監造方角色帳號（含組合不合法的，絕不回 None）。"""
        if not user or not user._dash_is_restricted():
            return None
        if user._dash_is_console_reader():
            return KIND_CONSOLE
        if user._dash_is_contractor_side():
            return KIND_CONTRACTOR
        return KIND_SUPERVISION_ROLE

    @api.model
    @tools.conditional(
        'xml' not in config['dev_mode'],
        tools.ormcache('self.env.uid', 'self.env.su', 'model_name', 'mode',
                       'tuple(self._compute_domain_context_values())'),
    )
    def _compute_domain(self, model_name, mode="read"):
        if self.env.context.get(CORE_PARENT_CTX) is CORE_PARENT_TOKEN:
            return super()._compute_domain(model_name, mode)
        kind = self._dash_scope_kind()
        if not kind:
            # 監造方與其他使用者：與原本完全相同
            return super()._compute_domain(model_name, mode)
        model = self.env[model_name]
        if model._abstract:
            return super()._compute_domain(model_name, mode)
        if model._transient:
            # 精靈：只看得到、改得到自己建的（Odoo 18 核心不限建立者：別人建的精靈以 id 就讀得到，related 欄位
            # 又是 sudo 算的）；建寫刪只放帳號自助白名單（見 SELF_SERVICE_TRANSIENT），
            # 另外範圍合格的後台角色帳號可以建、寫下載精靈（見 ROLE_DOWNLOAD_TRANSIENT）
            if (mode != 'read' and model_name not in SELF_SERVICE_TRANSIENT
                    and not self._dash_role_download_transient(model_name, mode)
                    and not self._dash_partner_transient(model_name, mode)):
                return list(DENY_DOMAIN)
            return self._dash_and(super()._compute_domain(model_name, mode), [('create_uid', '=', self.env.user.id)])

        core = super(IrRule, self.with_context(**{CORE_PARENT_CTX: CORE_PARENT_TOKEN}))._compute_domain(model_name, mode)
        user = self.env.user
        if mode != 'read':
            if (mode == 'write' and kind == KIND_CONTRACTOR and model_name in INVITED_COLLAB
                    and user.share and user._dash_scope_ok()):
                # 受邀協作：前台帳號只寫得到受邀的那幾份（建、刪照拒；內部營造方只讀，見 INVITED_COLLAB）
                return self._dash_and(core, self._dash_invited_domain(model_name, user))
            switch_domain = self._dash_switch_write_domain(model_name, mode, user, kind)
            if switch_domain is not None:
                if model_name in SWITCH_REPLACES_GROUP_RULES:
                    core = self._dash_core_global_domain(model_name, mode)
                return self._dash_and(core, switch_domain)
            attachment_domain = self._dash_partner_attachment_domain(model_name, user, kind)
            if attachment_domain is not None:
                return self._dash_and(core, attachment_domain)
            if model_name not in USER_OWNED_STATE:
                return list(DENY_DOMAIN)
            return self._dash_and(core, self._dash_framework_extra(model_name, mode, user))
        if model_name in FRAMEWORK_READ:
            return self._dash_and(core, self._dash_framework_extra(model_name, mode, user))
        if kind == KIND_CONSOLE or not user._dash_scope_ok():
            # 控台讀取帳號、範圍不合格的營造方：框架以外只剩本人的使用者與聯絡人（合約 §0b-16；
            # 控台讀取帳號同理——登入、啟用兩步驟驗證、建 API key 都以本人身分讀自己，11-06 整合測試實測）
            if model_name not in SELF_ONLY_WHEN_BLOCKED:
                return list(DENY_DOMAIN)
            extra = self._dash_with_odoobot(model_name, user, self._dash_self_domain(model_name, user))
            return expression.AND([core, extra]) if core else extra
        extra = self._dash_scope_read_domain(model_name, user, kind=kind)
        if extra is None:
            return list(DENY_DOMAIN)
        extra = self._dash_with_odoobot(model_name, user, extra)
        return expression.AND([core, extra]) if core else extra

    @api.model
    def _dash_partner_transient(self, model_name, mode):
        """段 3b：別家公司的人可以建、寫的暫存精靈（PARTNER_TRANSIENT），表上那個功能的「查」有開才算。"""
        feature = PARTNER_TRANSIENT.get(model_name)
        user = self.env.user
        if feature is None or mode not in ROLE_DOWNLOAD_TRANSIENT_MODES or user.share or not user._dash_scope_ok() \
                or SWITCH_MODEL not in self.env.registry:
            return False
        return self.env[SWITCH_MODEL]._backend_allowed(user, feature, 'read')

    @api.model
    def _dash_switch_custom_calendar_event(self, prefix, user, kind):
        """行事曆：自己主辦的、被邀請的。"""
        return ['|', (f'{prefix}user_id', '=', user.id), (f'{prefix}partner_ids', 'in', [user.partner_id.id])]

    @api.model
    def _dash_switch_custom_calendar_attendee(self, prefix, user, kind):
        """出席者：自己那一筆，以及看得到的行程上的出席者（行程頁要列出同場的人）。"""
        return expression.OR([[(f'{prefix}partner_id', '=', user.partner_id.id)],
                              self._dash_switch_custom_calendar_event(f'{prefix}event_id.', user, kind)])

    @api.model
    def _dash_switch_custom_calendar_attendee_write(self, prefix, user, kind):
        """出席者的寫入：回覆自己的邀請，或自己主辦的行程上的出席者。"""
        return ['|', (f'{prefix}partner_id', '=', user.partner_id.id), (f'{prefix}event_id.user_id', '=', user.id)]

    @api.model
    def _dash_switch_custom_doc_document(self, prefix, user, kind):
        """線上文件：自己建的、被邀請協作的、自己公司的（營造方＝範圍公司、監造方＝監造公司；不用 company_ids——
        營造方的允許公司含所承攬工程的監造公司）。公司與協作者寫進去的值由 partner_guard 檢查。"""
        companies = ([user.sudo().dash_scope_company_id.id] if kind == KIND_CONTRACTOR
                     else list(user._role_supervision_company_ids()))
        return ['|', '|', (f'{prefix}create_uid', '=', user.id), (f'{prefix}collaborator_ids', 'in', [user.id]),
                (f'{prefix}company_id', 'in', companies)]

    @api.model
    def _dash_switch_companies(self, user, kind):
        """別家公司的人自己的公司（營造方＝範圍公司、監造方＝監造公司）。"""
        return ([user.sudo().dash_scope_company_id.id] if kind == KIND_CONTRACTOR
                else list(user._role_supervision_company_ids()))

    @api.model
    def _dash_switch_custom_spreadsheet(self, prefix, user, kind):
        """試算表：自己擁有的、被點名可編輯／唯讀的、自己公司的（核心的擁有者／分享規則再 AND 上去）。
        公司空白的別人的不給；只靠「群組」分享的別人的也不給（群組分享會是全站共用）。"""
        return ['|', '|', '|', (f'{prefix}owner_id', '=', user.id), (f'{prefix}contributor_ids', 'in', [user.id]),
                (f'{prefix}reader_ids', 'in', [user.id]),
                (f'{prefix}company_id', 'in', self._dash_switch_companies(user, kind))]

    @api.model
    def _dash_switch_custom_spreadsheet_write(self, prefix, user, kind):
        """試算表的「改」：擁有者、被點名可編輯的人（OCA spreadsheet_owner_rule、spreadsheet_contributor_rule；
        不含唯讀分享與「自己公司的」，也不含群組分享——別家公司的帳號不帶其他群組）。"""
        return ['|', (f'{prefix}owner_id', '=', user.id), (f'{prefix}contributor_ids', 'in', [user.id])]

    @api.model
    def _dash_switch_custom_workspace_company(self, prefix, user, kind):
        """資料夾、模板：只給自己公司的（公司空白＝全站共用，不給）。"""
        return [(f'{prefix}company_id', 'in', self._dash_switch_companies(user, kind))]

    @api.model
    def _dash_switch_custom_task_own_in_scope(self, prefix, user, kind):
        """工項的改、刪：自己範圍內工程上、自己建的（見 SWITCH_WRITE_SPEC）。範圍算不出來回空條件（＝不放行）。"""
        scope = self._dash_scope_read_domain('project.task', user, kind=kind)
        if not scope:
            return []
        return expression.AND([scope, [(f'{prefix}create_uid', '=', user.id)]])

    @api.model
    def _dash_switch_custom_doc_template_own(self, prefix, user, kind):
        """文件範本的寫入：所屬公司是自己的公司（空白＝全站共用，不給）。"""
        return [(f'{prefix}company_id', 'in', self._dash_switch_companies(user, kind))]

    @api.model
    def _dash_switch_custom_doc_template_line_own(self, prefix, user, kind):
        """範本的簽約人、欄位：所屬範本是自己公司的那一份。"""
        return self._dash_switch_custom_doc_template_own(f'{prefix}template_id.', user, kind)

    @api.model
    def _dash_switch_custom_doc_template_option_own(self, prefix, user, kind):
        """範本欄位的選項：所屬欄位的範本是自己公司的那一份。"""
        return self._dash_switch_custom_doc_template_own(f'{prefix}field_id.template_id.', user, kind)

    @api.model
    def _dash_switch_custom_workspace_version(self, prefix, user, kind):
        """試算表版本：所屬試算表看得到才看得到（any 會套試算表自己的記錄規則，路徑式不會）。"""
        return [(f'{prefix}spreadsheet_id', 'any', [])]

    @api.model
    def _dash_switch_read_domain(self, model_name, user, kind):
        """段 3b：表上開了「查」才有的讀取範圍（SWITCH_READ）；不是內部受限帳號、表上沒開、不在清單回 None（＝拒）。"""
        spec = SWITCH_READ.get(model_name)
        if (spec is None or user.share or kind not in (KIND_CONTRACTOR, KIND_SUPERVISION_ROLE)
                or SWITCH_MODEL not in self.env.registry):
            return None
        Switch = self.env[SWITCH_MODEL]
        feature = Switch._model_features().get(model_name)
        if feature is None or not Switch._backend_allowed(user, feature, 'read'):
            return None
        return self._dash_switch_spec_domain(spec, '', user, kind)

    @api.model
    def _dash_switch_spec_domain(self, spec, prefix, user, kind):
        """SWITCH_READ 的一個型態 → 條件（prefix＝從被查的模型走到這一層的路徑加點）。"""
        shape = spec[0]
        if shape == SWITCH_SHAPE_LINE:
            return self._dash_switch_spec_domain(SWITCH_READ[spec[2]], f'{prefix}{spec[1]}.', user, kind)
        if shape == SWITCH_SHAPE_OWN:
            return [(f'{prefix}{spec[1]}', '=', user.id)]
        if shape == SWITCH_SHAPE_OWN_ANY:
            return expression.OR([[(f'{prefix}{name}', '=', user.id)] for name in spec[1]])
        if shape == SWITCH_SHAPE_ALL:
            return []
        if shape == SWITCH_SHAPE_CUSTOM:
            return getattr(self, f'_dash_switch_custom_{spec[1]}')(prefix, user, kind)
        if shape == SWITCH_SHAPE_MINE:
            return expression.OR([
                [(f'{prefix}{spec[1]}', '=', user.id)],
                self._dash_switch_spec_domain((SWITCH_SHAPE_COMPANY, spec[2], spec[3]), prefix, user, kind),
            ])
        project_prefix = f'{prefix}{spec[1]}.'
        if shape == SWITCH_SHAPE_PROJECT:
            return self._dash_project_condition(project_prefix, user, kind)
        if shape == SWITCH_SHAPE_CONTRACTOR:
            if kind == KIND_CONTRACTOR:
                return self._dash_contractor_condition(
                    prefix, spec[1], user.sudo().dash_scope_company_id.id, user, kind)
            return self._dash_project_condition(project_prefix, user, kind)
        if shape == SWITCH_SHAPE_COMPANY:
            companies = ([user.sudo().dash_scope_company_id.id] if kind == KIND_CONTRACTOR
                         else list(user._role_supervision_company_ids()))
            return [(f'{prefix}{spec[2]}', 'in', companies)] + self._dash_project_condition(project_prefix, user, kind)
        raise ValueError('SWITCH_READ 沒有這個型態：%s' % shape)

    @api.model
    def _dash_switch_write_domain(self, model_name, mode, user, kind):
        """權限開關表段 3：別家公司的人對 model_name 做 mode（create／write／unlink）的範圍；不放行回 None（＝照舊拒）。

        四個條件都要：內部帳號（前台帳號的寫入走路由與 sudo，不經這裡）、範圍合格、模型在 SWITCH_WRITABLE、
        表上那一格有開（access_switch._backend_allowed：受表管、那一欄已接上、含個人例外、不超過固定規則）。
        範圍＝讀取範圍（工程、營造廠、公司歸屬）；讀取範圍是空條件（＝不限）時也不放——寫入絕不能不限。
        表或例外一改就清快取（access_switch._switch_changed），這個結果跟著 _compute_domain 快取沒問題。
        """
        if (user.share or kind not in (KIND_CONTRACTOR, KIND_SUPERVISION_ROLE) or model_name not in SWITCH_WRITABLE
                or SWITCH_MODEL not in self.env.registry or not user._dash_scope_ok()):
            return None
        Switch = self.env[SWITCH_MODEL]
        feature = Switch._model_features().get(model_name)
        op = Switch._table_op(model_name, mode)
        if feature is None or op is None or not Switch._backend_allowed(user, feature, op):
            return None
        spec = SWITCH_WRITE_SPEC.get((model_name, mode)) or SWITCH_WRITE_SPEC.get(model_name)
        if spec:   # 寫入範圍和讀取範圍不同的（行事曆、待辦、試算表）；(模型, 動作) 優先
            return self._dash_switch_spec_domain(spec, '', user, kind) or None
        return self._dash_scope_read_domain(model_name, user, kind=kind) or None

    @api.model
    def _dash_core_global_domain(self, model_name, mode):
        """核心規則裡只取全域規則（不分群組的，例：多公司隔離）的交集；用在 SWITCH_REPLACES_GROUP_RULES。

        和核心 ir.rule._compute_domain 同一個算法，少了群組規則那一段（這幾個模型沒有 _inherits，不用補父模型）。
        """
        assert not self.env[model_name]._inherits, model_name
        eval_context = self._eval_context()
        domains = [expression.normalize_domain(safe_eval(rule.domain_force, eval_context) if rule.domain_force else [])
                   for rule in self._get_rules(model_name, mode=mode).sudo() if not rule.groups]
        return expression.AND(domains) if domains else []

    @api.model
    def _dash_partner_attachment_domain(self, model_name, user, kind):
        """別家公司的人建、改、刪附件的條件（見 PARTNER_ATTACHMENT）；不是這種情況回 None（＝照舊拒）。"""
        if (model_name != PARTNER_ATTACHMENT or user.share or kind not in (KIND_CONTRACTOR, KIND_SUPERVISION_ROLE)
                or not user._dash_scope_ok()):
            return None
        return ['&', '&', ('create_uid', '=', user.id), ('public', '=', False),
                '|', ('res_model', '=', False), ('res_model', 'in', sorted(SWITCH_WRITABLE))]

    @api.model
    def _dash_role_download_transient(self, model_name, mode):
        """A2：這個暫存模型是不是「範圍合格的後台角色帳號可以建立、修改」的下載精靈。"""
        if mode not in ROLE_DOWNLOAD_TRANSIENT_MODES or model_name not in ROLE_DOWNLOAD_TRANSIENT:
            return False
        user = self.env.user
        return bool(user._is_role_account() and user._dash_scope_ok())

    @api.model
    def _dash_with_odoobot(self, model_name, user, extra):
        """受限的內部帳號讀得到 OdooBot 的聯絡人（S2-D 的根因，審查 review4-skeptic F4）。

        內部帳號第一次打開後台時，核心 mail_bot `_on_webclient_bootstrap` → `_init_odoobot` →
        `discuss.channel.channel_get([OdooBot, 本人])` 以本人身分讀兩個聯絡人的名稱（mail/models/discuss/discuss_channel.py:1086）。
        聯絡人規則只剩本人（範圍不合格）或範圍內的人時讀不到 OdooBot → AccessError → 被導回 /web/login?error=access，
        連啟用兩步驟驗證的畫面都進不去（dev 的 kangyouchuan 從 3c6f188 起就是這樣）。OdooBot（base.partner_root）是系統聯絡人，
        沒有業務資料。前台帳號（share）不跑 _init_odoobot（核心只對內部帳號），條件逐字不變；控台讀取帳號只呼叫控台取資料方法、
        不開網頁後台，條件也逐字不變（既有帳號行為不變）。
        """
        if (model_name != NARROW_PARTNERS or not user._dash_is_restricted_internal()
                or user._dash_is_console_reader()):
            return extra
        odoobot = self.env.ref(ODOOBOT_PARTNER_XMLID, raise_if_not_found=False)
        if not odoobot:
            return extra
        return expression.OR([extra, [('id', '=', odoobot.id)]])

    @api.model
    def _dash_and(self, core, extra):
        """核心值 AND 本模組條件；沒有額外條件回核心值本身（[] 也照回，＝核心不限制）。"""
        if not extra:
            return core
        return expression.AND([core, extra]) if core else list(extra)

    @api.model
    def _dash_framework_extra(self, model_name, mode, user):
        """框架照舊／使用者自有狀態模型對受限帳號的收窄條件（見 NOT_PUBLIC_CHANNEL 等常數）；沒有回 None。"""
        if model_name == 'discuss.channel':
            return list(NOT_PUBLIC_CHANNEL)
        if model_name == 'discuss.channel.member':
            return list(NOT_PUBLIC_CHANNEL_MEMBER)
        if model_name == 'mail.message' and mode == 'read':
            if user._dash_is_blocked_internal():
                # S2-D（審查 review5-skeptic F1）：範圍不合格（組合不合法；DASH_REQUIRE_TOTP 為 True 時另含沒開 TOTP）的受限內部帳號，
                # 業務單據上的訊息一律讀不到——核心准「被通知的人」讀訊息，收件匣就會有業務訊息本文與單據名稱。對話照常（OdooBot 引導、私訊）。
                # 收件人那一側也拿掉它們（restricted_mail.py 檔頭八），否則別人發訊息時組站內通知會讀不到而失敗。
                return list(NOT_INTERNAL_NOTE) + [('model', '=', DISCUSS_CHANNEL_MODEL)]
            return list(NOT_INTERNAL_NOTE)
        if model_name == 'ir.attachment' and mode == 'read' and user._dash_is_restricted_internal():
            return list(NOT_ONLY_ON_INTERNAL_NOTES)
        if model_name == 'ir.filters' and mode != 'read':
            return [('user_id', '=', user.id)]
        return None

    @api.model
    def _dash_scope_read_domain(self, model_name, user, kind=None):
        """受限帳號（範圍已確認合格）對白名單模型的讀取條件；不在白名單回 None（＝拒）。

        kind 沒給時依 user 算。監造方角色帳號走 _dash_supervision_role_read_domain；營造方（含營造方角色帳號）在這裡：
        不是角色帳號的（前台營造帳號、營造廠主管）產生的條件與 S1 之前逐字相同（_dash_project_condition 對它們不加任何東西）。
        """
        kind = kind or self._dash_kind_of(user)
        if kind == KIND_SUPERVISION_ROLE:
            return self._dash_supervision_role_read_domain(model_name, user)
        scope = user.sudo().dash_scope_company_id
        scope_id = scope.id
        role = user._is_role_account()
        # 意見回饋（2026-12-10 使用者：「意見回饋大家都要可以增加，要不然就無法所有使用者都寫意見回饋」）：營造方也讀得到
        # 自己建的客服單與建單要選的類別、發生功能（與監造方角色帳號同一條，見 ROLE_FEEDBACK_OWN）。能不能建看權限開關表
        # 手機「意見回饋」那一列（construction_helpdesk _role_feedback_allowed）；這裡只放「讀自己的」。
        if model_name == ROLE_FEEDBACK_OWN:
            return [('create_uid', '=', user.id)]
        if model_name in ROLE_FEEDBACK_REFERENCE:
            return []
        if model_name in CONTRACTOR_LEVEL:
            return self._dash_contractor_condition('', CONTRACTOR_LEVEL[model_name], scope_id, user, kind)
        if model_name in CONTRACTOR_LEVEL_LINES:
            parent_field, parent_model = CONTRACTOR_LEVEL_LINES[model_name]
            return self._dash_contractor_condition(
                parent_field + '.', CONTRACTOR_LEVEL[parent_model], scope_id, user, kind)
        if model_name in PROJECT_LEVEL:
            return self._dash_project_condition(self._dash_prefix(PROJECT_LEVEL[model_name]), user, kind)
        if model_name in COMPANY_OWNED_LEVEL:
            return self._dash_company_owned_condition(model_name, user, [('company_id', '=', scope_id)])
        if model_name in INSPECTION_TEMPLATE_LEVEL:
            if role:
                # 營造方角色帳號：與監造方同一份（工程條件含主管的成員＋狀態；fix2-R，審查 red-team r2 G3-1）
                return self._dash_role_template_condition(INSPECTION_TEMPLATE_LEVEL[model_name], user, kind)
            return self._dash_inspection_template_condition(INSPECTION_TEMPLATE_LEVEL[model_name], scope_id)
        if model_name in INVITED_COLLAB or model_name in INVITED_COLLAB_SUPPORT_READ:
            # 段 3b：別家公司的內部帳號在表上開了「文件編輯器」的查 → 照開關表的範圍（自己建的、被邀請的、自己公司的；
            # 範本只讀）。前台帳號、表上沒開的照舊（下面兩條）
            switch_domain = self._dash_switch_read_domain(model_name, user, kind)
            if switch_domain is not None:
                return switch_domain
            if role:
                return None     # 角色帳號暫時沒有線上文件協作（S1 預設決定，之後再補）
            if model_name in INVITED_COLLAB:
                return self._dash_invited_domain(model_name, user)
            return []   # 照核心值（見 INVITED_COLLAB_SUPPORT_READ）
        if role:
            role_domain = self._dash_role_category_domain(model_name, user, kind)
            if role_domain is not None:
                return role_domain
        if model_name in NARROW_BY_COMPANY:
            return [('company_id', '=', scope_id)]
        if model_name == NARROW_USERS:
            # 自己＋同一範圍公司的帳號（看範圍公司欄位，不看使用者自己改得到的 company_id）
            return ['|', ('id', '=', user.id), ('dash_scope_company_id', '=', scope_id)]
        if model_name == NARROW_PARTNERS:
            # 自己的聯絡人＋範圍公司本身與其下聯絡人＋屬於範圍公司的聯絡人＋同範圍帳號的聯絡人
            # （必須涵蓋上面 res.users 條件裡帳號的聯絡人：res.users 以 _inherits 掛在 res.partner 上）
            return [
                '|', '|', '|',
                ('id', '=', user.partner_id.id),
                ('commercial_partner_id', '=', scope.partner_id.id),
                ('company_id', '=', scope_id),
                ('user_ids.dash_scope_company_id', '=', scope_id),
            ]
        return self._dash_switch_read_domain(model_name, user, kind)   # 段 3b：表上開了「查」的才有，否則拒

    @api.model
    def _dash_supervision_role_read_domain(self, model_name, user):
        """監造方角色帳號（範圍已確認合格）的讀取條件；不在白名單回 None（＝拒）。

        監造公司＝user._role_supervision_company_ids()（允許公司裡不是營造廠的）。看得到所有營造廠的紀錄
        （與前台監造老闆相同）。人員與聯絡人明確限監造公司——**不可**沿用營造方「範圍公司」的公式：範圍公司空白時
        那個公式會變成「公司空白的聯絡人全看得到」（dev 87 筆聯絡人有 83 筆公司空白；抗辯 skeptic high）。
        """
        kind = KIND_SUPERVISION_ROLE
        companies = user._role_supervision_company_ids()
        if model_name in CONTRACTOR_LEVEL:
            return self._dash_project_condition(self._dash_prefix(CONTRACTOR_LEVEL[model_name]), user, kind)
        if model_name in CONTRACTOR_LEVEL_LINES:
            parent_field, parent_model = CONTRACTOR_LEVEL_LINES[model_name]
            return self._dash_project_condition(
                self._dash_prefix(f'{parent_field}.{CONTRACTOR_LEVEL[parent_model]}'), user, kind)
        if model_name in PROJECT_LEVEL:
            return self._dash_project_condition(self._dash_prefix(PROJECT_LEVEL[model_name]), user, kind)
        if model_name in COMPANY_OWNED_LEVEL:
            return self._dash_company_owned_condition(model_name, user, [('company_id', 'in', companies)])
        if model_name in INSPECTION_TEMPLATE_LEVEL:
            return self._dash_role_template_condition(INSPECTION_TEMPLATE_LEVEL[model_name], user, kind)
        if model_name == ROLE_FEEDBACK_OWN:
            return [('create_uid', '=', user.id)]   # 見 ROLE_FEEDBACK_OWN：只有自己建的
        if model_name in ROLE_FEEDBACK_REFERENCE:
            return []
        role_domain = self._dash_role_category_domain(model_name, user, kind)
        if role_domain is not None:
            return role_domain
        if model_name in NARROW_BY_COMPANY:
            return [('company_id', 'in', companies)]
        if model_name == NARROW_USERS:
            return ['|', ('id', '=', user.id), ('company_ids', 'in', companies)]
        if model_name == NARROW_PARTNERS:
            # 自己的聯絡人＋屬於監造公司的聯絡人＋監造公司本身的聯絡人＋上面 res.users 條件裡帳號的聯絡人
            # （res.users 以 _inherits 掛在 res.partner 上，兩邊要對得起來）
            company_partners = self.env['res.company'].sudo().browse(companies).partner_id.ids
            return [
                '|', '|', '|',
                ('id', '=', user.partner_id.id),
                ('company_id', 'in', companies),
                ('id', 'in', company_partners),
                ('user_ids.company_ids', 'in', companies),
            ]
        # 受邀協作（dobtor）與其範本：角色帳號拒（S1 預設決定）；其他：表上開了「查」的（段 3b）才有，否則拒
        return self._dash_switch_read_domain(model_name, user, kind)

    @api.model
    def _dash_role_template_condition(self, prefix, user, kind):
        """角色帳號（兩方）的自主檢查樣板與明細：全域樣板＋範圍內工程的樣板＋範圍內工程的自主檢查用到的樣板
        （比照營造方的四路 OR；one2many 那兩路用 any，主管的「成員」「狀態」與「公司／營造廠」才會落在同一張檢查的工程上）。"""
        return expression.OR([
            [(f'{prefix}project_id', '=', False)],
            self._dash_project_condition(f'{prefix}project_id.', user, kind),
            [(f'{prefix}dash_general_inspection_ids', 'any',
              self._dash_project_condition('project_id.', user, kind))],
            [(f'{prefix}dash_reservation_inspection_ids', 'any',
              self._dash_project_condition('project_id.', user, kind))],
        ])

    @api.model
    def _dash_role_category_domain(self, model_name, user, kind):
        """角色帳號才有的幾類（ROLE_PROJECT_LEVEL／ROLE_ESTIMATE_CHILD／ROLE_COST_ANALYSIS，A1 加的
        ROLE_CONTRACTOR_LEVEL_LINES／ROLE_OWN_COMPANY_LEVEL／ROLE_REFERENCE_READ／ROLE_REFERENCE_BY_ALLOWED_COMPANY，A3 加的
        ROLE_GLOBAL_OR_OWN_COMPANY／文件樣板 ROLE_DOCUMENT_TEMPLATE_MODEL）與監造方限定的
        ROLE_SUPERVISION_ONLY_PROJECT_LEVEL；不屬於這幾類回 None（營造方對監造方限定類也回 None＝拒）。"""
        contractor = kind == KIND_CONTRACTOR
        scope_id = user.sudo().dash_scope_company_id.id
        if model_name in ROLE_REFERENCE_READ:
            return []   # 照核心值（見 ROLE_REFERENCE_READ）
        if model_name in ROLE_REFERENCE_BY_ALLOWED_COMPANY:
            field = ROLE_REFERENCE_BY_ALLOWED_COMPANY[model_name]
            return ['|', (field, '=', False), (field, 'in', user.sudo().company_ids.ids)]
        if model_name in ROLE_OWN_COMPANY_LEVEL:
            companies = [scope_id] if contractor else user._role_supervision_company_ids()
            return [(ROLE_OWN_COMPANY_LEVEL[model_name], 'in', companies)]
        if model_name in ROLE_GLOBAL_OR_OWN_COMPANY:
            global_field, company_field = ROLE_GLOBAL_OR_OWN_COMPANY[model_name]
            companies = [scope_id] if contractor else user._role_supervision_company_ids()
            return ['|', (global_field, '=', True), (company_field, 'in', companies)]
        if model_name == ROLE_DOCUMENT_TEMPLATE_MODEL:
            companies = [scope_id] if contractor else user._role_supervision_company_ids()
            return expression.OR([
                [('is_default', '=', True)],
                [('project_id', '!=', False)] + self._dash_project_condition('project_id.', user, kind),
                [('project_id', '=', False), ('company_id', 'in', companies)],
            ])
        if model_name in ROLE_CONTRACTOR_LEVEL_LINES:
            parent_field, parent_model = ROLE_CONTRACTOR_LEVEL_LINES[model_name]
            project_field = CONTRACTOR_LEVEL[parent_model]
            if contractor:
                return self._dash_contractor_condition(f'{parent_field}.', project_field, scope_id, user, kind)
            return self._dash_project_condition(self._dash_prefix(f'{parent_field}.{project_field}'), user, kind)
        if model_name in ROLE_SUPERVISION_ONLY_PROJECT_LEVEL:
            if kind != KIND_SUPERVISION_ROLE:
                return None
            return self._dash_project_condition(
                self._dash_prefix(ROLE_SUPERVISION_ONLY_PROJECT_LEVEL[model_name]), user, kind)
        if model_name in ROLE_PROJECT_LEVEL:
            prefix = self._dash_prefix(ROLE_PROJECT_LEVEL[model_name])
            domain = self._dash_project_condition(prefix, user, kind)
            if contractor and model_name in ROLE_SINGLE_CONTRACTOR_ONLY:
                domain = domain + self._dash_single_contractor_condition(prefix, scope_id)
            return domain
        if model_name in ROLE_ESTIMATE_CHILD:
            estimate_field, project_field = ROLE_ESTIMATE_CHILD[model_name]
            prefix = f'{project_field}.'
            domain = self._dash_project_condition(prefix, user, kind)
            if contractor:
                domain = ([(f'{estimate_field}.contractor_company_id', '=', scope_id)] + domain
                          + self._dash_single_contractor_condition(prefix, scope_id))
            return domain
        if model_name in ROLE_COST_ANALYSIS:
            project_path, company_path = ROLE_COST_ANALYSIS[model_name]
            prefix = f'{project_path}.'
            in_scope = self._dash_project_condition(prefix, user, kind)
            if contractor:
                return ([(project_path, '!=', False)] + in_scope
                        + self._dash_single_contractor_condition(prefix, scope_id))
            if user._role_level_raw() == ROLE_LEVEL_BOSS:
                # 沒有工程的成本分析只給監造老闆，而且限監造公司的（核心另有公司規則，這裡再明寫一次）
                return expression.OR([
                    [(project_path, '=', False), (company_path, 'in', user._role_supervision_company_ids())],
                    in_scope,
                ])
            return in_scope
        return None

    @api.model
    def _dash_prefix(self, path):
        """欄位路徑 → 條件前綴（'' 表示 project.project 本身，否則加一個點）。"""
        return f'{path}.' if path else ''

    @api.model
    def _dash_company_owned_condition(self, model_name, user, company_condition):
        """公司自有的行政資料（COMPANY_OWNED_LEVEL）：company_condition＝所屬公司是自己的公司；
        後台主管（角色帳號 manager 層級）再 AND 參與成員、而且工程不是未開始／終止——與 _dash_project_condition
        的主管那一段同一組條件，所以沒掛工程的資料主管看不到。老闆與不是角色帳號的營造方只有公司條件。"""
        domain = list(company_condition)
        if user._role_level_raw() == ROLE_LEVEL_MANAGER:
            prefix = self._dash_prefix(COMPANY_OWNED_LEVEL[model_name])
            member = ['&', (f'{prefix}member_user_ids', 'in', [user.id]),
                      (f'{prefix}state', 'not in', list(MANAGER_EXCLUDED_PROJECT_STATES))]
            personal = COMPANY_OWNED_PERSONAL.get(model_name)
            # 自己負責的（見 COMPANY_OWNED_PERSONAL）或參與工程的；所屬公司的條件在最外層，兩者都要先符合它
            domain += (['|', (personal, '=', user.id)] + member) if personal else member
        return domain

    @api.model
    def _dash_project_condition(self, prefix, user, kind):
        """工程條件（prefix＝到工程的路徑加點；'' 表示 project.project 本身）。

        * 營造方：工程的營造廠含範圍公司；監造方角色帳號：工程的公司在監造公司內。
        * 主管（角色帳號層級 manager）：再 AND 參與成員、而且工程不是未開始／終止——工程本身與子資料都套
          （fix1-C；S1 原本只套在工程本身，後台會比手機寬）。老闆不加狀態條件（手機新增的未開始工程要看得到）。
        * 不是角色帳號的營造方（前台營造帳號、營造廠主管）：只有第一條，與 S1 之前的條件逐字相同。
        """
        if kind == KIND_CONTRACTOR:
            domain = [(f'{prefix}contractor_company_ids', 'in', [user.sudo().dash_scope_company_id.id])]
        else:
            domain = [(f'{prefix}company_id', 'in', user._role_supervision_company_ids())]
        if user._role_level_raw() == ROLE_LEVEL_MANAGER:
            domain.append((f'{prefix}member_user_ids', 'in', [user.id]))
            # 未開始、終止的工程：工程本身與底下所有資料一律看不到（與手機前台主管一致；fix1-C 審查 skeptic F2）
            domain.append((f'{prefix}state', 'not in', list(MANAGER_EXCLUDED_PROJECT_STATES)))
        return domain

    @api.model
    def _dash_single_contractor_condition(self, prefix, scope_id):
        """工程的營造廠只有範圍公司一家（多營造廠共用的工程，損益與成本不給營造方看）。

        與工程條件的「營造廠含範圍公司」一起用＝恰好一家；營造廠清單裡有任何別家（含公司類型不是營造廠的髒資料、
        封存的公司）都算多家（拒絕方向）。用 not any 表達，不必另加 stored 欄位。
        子條件明寫 active 才不會被 active_test 自動濾掉封存的公司（核心 _search 只在條件沒提到 active 時才補）。
        """
        return [(f'{prefix}contractor_company_ids', 'not any',
                 [('id', '!=', scope_id), ('active', 'in', [True, False])])]

    @api.model
    def _dash_invited_domain(self, model_name, user):
        """受邀協作（合約 §0b-29）：協作者含自己的那幾筆。"""
        return [(INVITED_COLLAB[model_name], 'in', [user.id])]

    @api.model
    def _dash_self_domain(self, model_name, user):
        """範圍不合格的營造方只讀得到本人（合約 §0b-16）：自己的使用者、自己的聯絡人。"""
        if model_name == NARROW_USERS:
            return [('id', '=', user.id)]
        return [('id', '=', user.partner_id.id)]

    @api.model
    def _dash_inspection_template_condition(self, prefix, scope_id):
        """自主檢查樣板（及其明細）：全域、可見工程的、或可見工程的自主檢查用到的（見 INSPECTION_TEMPLATE_LEVEL）。"""
        visible = [scope_id]
        return [
            '|', '|', '|',
            (f'{prefix}project_id', '=', False),
            (f'{prefix}project_id.contractor_company_ids', 'in', visible),
            (f'{prefix}dash_general_inspection_ids.project_id.contractor_company_ids', 'in', visible),
            (f'{prefix}dash_reservation_inspection_ids.project_id.contractor_company_ids', 'in', visible),
        ]

    @api.model
    def _dash_contractor_condition(self, prefix, project_field, scope_id, user, kind):
        """營造廠層級條件：歸屬是我的範圍公司 且 所屬工程的營造廠仍含我的範圍公司（撤權即失效）。
        營造方主管角色帳號另外 AND 參與成員（_dash_project_condition）；其他營造方與 S1 之前逐字相同。"""
        return ([(f'{prefix}contractor_company_id', '=', scope_id)]
                + self._dash_project_condition(f'{prefix}{project_field}.', user, kind))

    def _make_access_error(self, operation, records):
        # 被本規則擋下時，訊息後面補一句原因（核心訊息找不到對應的規則記錄，看不出為什麼）
        error = super()._make_access_error(operation, records)
        kind = self._dash_scope_kind()
        if not kind:
            return error
        if kind == KIND_CONSOLE:
            note = DENY_NOTE_CONSOLE
        elif self.env.user._is_role_account():
            note = DENY_NOTE_ROLE
        else:
            note = DENY_NOTE_CONTRACTOR
        dash_error = AccessError(f'{error.args[0]}\n\n{note}')
        if getattr(error, 'context', None):
            dash_error.context = error.context
        return dash_error


class SelfInspectionType(models.Model):
    """樣板被哪些自主檢查用到：只給上面的範圍規則用（「可見工程的自主檢查用到的樣板」），畫面不顯示。"""
    _inherit = 'self.inspection.type'

    dash_general_inspection_ids = fields.One2many(
        'general.self.inspection', 'inspection_type_id', string='使用此樣板的一般式自主檢查')
    dash_reservation_inspection_ids = fields.One2many(
        'reservation.self.inspection', 'inspection_type_id', string='使用此樣板的預約式自主檢查')
