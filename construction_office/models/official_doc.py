# -*- coding: utf-8 -*-
"""公文登錄與搜尋（淞源 2026-11-10 會議 C10）。

淞源技師：只要很基本的——能用時間或關鍵字找到公文，在外面用手機也找得到，不用一個個點半天。
老闆：就是一個搜尋功能加總表，原則上按標案分開；簽辦不做（50 人以上再說）。

所以這裡只做「登錄＋搜尋」：收文／發文、公文日期、機關、文號、主旨、附件，另有選填的辦理期限與狀態
（給之後的期限提醒用）。沒有簽辦流程、沒有電子公文交換。

誰看得到（重點）
----------------
公文是「某一家公司的」（company_id，所屬公司），不是工程上每一方都能看：
* 同一個工程上的監造與營造廠，彼此看不到對方的公文——要給外人看，走參觀帳號逐份指定。
* 營造方帳號建立的公文，所屬公司一律是它自己的範圍公司（不管傳入什麼值），之後也不能改。
* 前台成員只看得到自己參與工程的公文；沒掛工程的（公司共通的）只有老闆與後台人員看得到。
規則在 security/office_rules.xml；受限帳號（營造方、角色帳號）另由 construction_company_dashboard 的
rule_scope 收窄成「所屬公司＝自己的公司」。

收發文號
--------
register_no 是我方自己編的號（收文號／發文號），建立時自動給：民國年度 3 碼＋流水號 4 碼，每家公司的收文、發文
各一條序號，每年從 1 起。doc_number（文號）是公文上印的字號：收文＝對方的發文字號，照舊手填；發文沒填時，
公司有設「發文代字」（res.company.official_doc_prefix）就自動帶「○○字第1150001號」。

附件
----
附件就是掛在這筆公文上的 ir.attachment（res_model／res_id），attachment_ids 是唯讀的計算欄位。
刻意不做成可寫的 Many2many：那樣呼叫端可以把別人單據的附件 id 塞進來，再從前台下載端點把檔案拿走。
"""
import base64
import binascii
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.construction_supervision_base.utils.local_date import local_today

from . import official_doc_pdf as pdf

DIRECTION_INCOMING = 'incoming'
DIRECTION_OUTGOING = 'outgoing'
DIRECTION_SELECTION = [
    (DIRECTION_INCOMING, '收文'),
    (DIRECTION_OUTGOING, '發文'),
]
STATE_PENDING = 'pending'
STATE_DONE = 'done'
STATE_FILED = 'filed'
STATE_SELECTION = [
    (STATE_PENDING, '待辦'),
    (STATE_DONE, '已辦'),
    (STATE_FILED, '存查'),
]
# 關鍵字要比對的欄位（主旨、文號、機關、我方的收發文號）
KEYWORD_FIELDS = ('subject', 'doc_number', 'organization', 'register_no')

# 收發文號（淞源 2026-11-26 書面需求：收文號、發文號分開編；使用者 2026-11-27 選「照政府的做法」）。
# 政府公文：收文機關自己編收文號；發文字號＝機關代字＋「字第」＋文號＋「號」，文號開頭是民國年度。
# 這裡：民國年度 3 碼＋流水號 4 碼（例 1150001）；每家公司的收文、發文各一條序號，每年從 1 起。
REGISTER_SEQUENCE_CODES = {
    DIRECTION_INCOMING: 'construction.official.doc.incoming',
    DIRECTION_OUTGOING: 'construction.official.doc.outgoing',
}
REGISTER_LABELS = {DIRECTION_INCOMING: '收文號', DIRECTION_OUTGOING: '發文號'}
REGISTER_SERIAL_DIGITS = 4
ROC_YEAR_OFFSET = 1911
ROC_YEAR_DIGITS = 3
OUTGOING_NUMBER_FORMAT = '%s字第%s號'       # 發文字號：公司的發文代字、發文號
# 寫入時帶這個 context＝這次寫的是系統取的號，不要再觸發「換了收發文就重新取號」
REGISTER_ASSIGN_CONTEXT = 'office_register_no_assign'
# 「最近收文」＝含今天往回幾天內收到的（公司儀表板的重要訊息；淞源 2026-11-26：有公文進來要看得到）
RECENT_INCOMING_DAYS = 7
RECENT_INCOMING_LIMIT = 20             # 最近收文最多列幾件（件數另外給全部）
# 電子公文 PDF 帶欄位：可帶入的欄位（已經有值的不覆蓋）與給人看的欄位名稱
PDF_AUTOFILL_LABELS = {
    'subject': '主旨', 'doc_date': '公文日期', 'doc_number': '文號', 'organization': '機關／單位'}
PDF_STATUS_MESSAGES = {
    pdf.STATUS_SCANNED: '這份是掃描檔，抽不出文字，請手填。',
    pdf.STATUS_NOT_PDF: '這個檔案不是 PDF，請手填。',
    pdf.STATUS_TOO_LARGE: '檔案太大（上限 %d MB），請手填。' % (pdf.MAX_PDF_BYTES // (1024 * 1024)),
    pdf.STATUS_UNREADABLE: '這個 PDF 讀不出來，請手填。',
}
PDF_NOTHING_FOUND = '這份 PDF 抽不出公文欄位，請手填。'
PDF_ALL_KEPT = '欄位都已經有內容，沒有覆蓋。'
PDF_FILLED = '已從 PDF 帶入：%s。請看過確認後再存檔。'
PDF_FILLED_KEPT = '已從 PDF 帶入：%s。（%s 已有內容，沒有覆蓋。）請看過確認後再存檔。'
# 非儲存欄位：上傳區的暫存值，建立／寫入時改存成附件
PDF_TRANSIENT_FIELDS = ('import_pdf', 'import_pdf_name', 'import_pdf_hint')
PDF_DEFAULT_ATTACHMENT_NAME = '公文.pdf'


class ConstructionOfficialDoc(models.Model):
    _name = 'construction.official.doc'
    _description = '公文'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'doc_date desc, id desc'
    _rec_name = 'subject'

    _sql_constraints = [
        ('register_no_unique', 'unique(company_id, direction, register_no)',
         '同一家公司的收文號（或發文號）不能重複。'),
    ]

    active = fields.Boolean(string='啟用', default=True)
    subject = fields.Char(string='主旨', required=True, index='trigram', tracking=True)
    direction = fields.Selection(
        DIRECTION_SELECTION, string='收／發文', required=True, default=DIRECTION_INCOMING, index=True, tracking=True)
    doc_date = fields.Date(
        string='公文日期', required=True, default=lambda self: local_today(), index=True, tracking=True,
        help='公文上的發文日期')
    receive_date = fields.Date(string='收文日期', help='我方實際收到的日期（收文才填）')
    organization = fields.Char(
        string='機關／單位', index='trigram', tracking=True,
        help='收文＝來文機關；發文＝受文者')
    doc_number = fields.Char(string='文號', index='trigram', tracking=True, help='發文字號')
    register_no = fields.Char(
        string='收發文號', readonly=True, copy=False, index=True,
        help='我方自己編的號：收文＝收文號，發文＝發文號。民國年度 3 碼＋流水號 4 碼（例 1150001）；'
             '每家公司的收文、發文各一條，每年從 1 起。建立時自動給，不能手改。'
             '（來文上對方的發文字號填在「文號」。）')
    project_id = fields.Many2one(
        'project.project', string='所屬工程', index=True, ondelete='restrict', tracking=True,
        help='這份公文屬於哪個工程；公司共通的公文可以不填')
    company_id = fields.Many2one(
        'res.company', string='所屬公司', required=True, index=True, ondelete='restrict',
        default=lambda self: self._default_company_id(), tracking=True,
        help='這份公文是哪一家公司的。只有這家公司的帳號看得到；營造方帳號建立的一律是它自己的公司。'
             '帳號有設「代操作公司」的，預設帶那家公司。')
    summary = fields.Text(string='說明')
    note = fields.Text(string='備註')

    # 辦理：選填。有辦理期限的公文會出現在期限待辦裡
    reply_deadline = fields.Date(string='辦理期限', index=True, tracking=True)
    state = fields.Selection(
        STATE_SELECTION, string='辦理狀態', required=True, default=STATE_FILED, index=True, tracking=True,
        help='存查＝不需要辦理；有填辦理期限的新公文預設是待辦')
    responsible_user_id = fields.Many2one(
        'res.users', string='承辦人', ondelete='set null', tracking=True)
    is_overdue = fields.Boolean(
        string='已逾期', compute='_compute_deadline_status', search='_search_is_overdue',
        help='待辦且辦理期限已過（不儲存：每次讀都以今天計算，不會過期）')
    days_left = fields.Integer(
        string='剩餘天數', compute='_compute_deadline_status',
        help='待辦公文距離辦理期限的天數；負數＝已逾期幾天')

    # 從電子公文 PDF 帶入（非儲存：只在表單上用；存檔時 PDF 會存成這筆公文的附件）
    # store=False 要明寫：Binary／Char 預設會建資料庫欄位（2026-12-01 審查附帶發現）
    import_pdf = fields.Binary(
        string='上傳電子公文 PDF', store=False, attachment=False, copy=False,
        help='上傳電子公文 PDF，自動帶出主旨、公文日期、文號、機關。已經有內容的欄位不會被覆蓋；掃描檔抽不出文字，請手填。')
    import_pdf_name = fields.Char(string='PDF 檔名', store=False, copy=False)
    import_pdf_hint = fields.Char(string='帶入結果', store=False, copy=False, readonly=True)

    attachment_ids = fields.Many2many(
        'ir.attachment', string='附件', compute='_compute_attachment_ids', compute_sudo=True,
        help='掛在這筆公文上的檔案（後台在下方對話區用迴紋針上傳；手機在新增公文時上傳）')
    attachment_count = fields.Integer(string='附件數', compute='_compute_attachment_ids', compute_sudo=True)

    # ── 計算 ──────────────────────────────────────────────────────────────
    @api.depends('reply_deadline', 'state')
    def _compute_deadline_status(self):
        today = local_today()
        for doc in self:
            pending = doc.state == STATE_PENDING and doc.reply_deadline
            doc.days_left = (doc.reply_deadline - today).days if pending else 0
            doc.is_overdue = bool(pending and doc.reply_deadline < today)

    @api.model
    def _search_is_overdue(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise ValidationError('「已逾期」只能用「是／不是」篩選。')
        overdue = [('state', '=', STATE_PENDING), ('reply_deadline', '<', local_today())]
        if (operator == '=') == value:
            return overdue
        return ['|', '|', ('state', '!=', STATE_PENDING), ('reply_deadline', '=', False),
                ('reply_deadline', '>=', local_today())]

    def _compute_attachment_ids(self):
        Attachment = self.env['ir.attachment']
        groups = {}
        if self.ids:
            for attachment in Attachment.search(
                    [('res_model', '=', self._name), ('res_id', 'in', self.ids)], order='id'):
                groups.setdefault(attachment.res_id, Attachment.browse())
                groups[attachment.res_id] |= attachment
        for doc in self:
            doc.attachment_ids = groups.get(doc.id, Attachment.browse())
            doc.attachment_count = len(doc.attachment_ids)

    # ── 建立／寫入 ────────────────────────────────────────────────────────
    @api.model
    def _acting_contractor_company(self):
        """目前使用者是營造方時，回傳它的範圍公司（判定用 env.user，sudo 也一樣）；不是營造方回 None。
        營造方但範圍不合格 → 拒絕（不能替不知道是哪家的公司建公文）。"""
        user = self.env.user
        if not user._dash_is_contractor_side():
            return None
        scope = user.sudo().dash_scope_company_id
        if not scope:
            raise AccessError('帳號的範圍公司未設定，不能建立公文。')
        return scope

    @api.model
    def _project_company_for_new_doc(self, project_id):
        """沒指定所屬公司時要歸的公司：工程所屬公司在登入者這次可用的公司（env.companies）裡就歸它，否則回空。

        營造廠客戶庫（例 songyuan1）的文書帳號是代操作員，預設公司＝主公司、工程掛在營造廠公司底下；
        照預設歸主公司的話，營造廠自己的人看不到、收文號也另起一組（2026-12-01 文書帳號走查 P1）。
        監造方共用庫的工程本來就掛監造公司，結果不變。工程只讀所屬公司這一欄（sudo：呼叫端已確認看得到工程）。
        只適用後台內部帳號：前台帳號是某一方的人（監造方前台的允許公司可能含營造廠），歸工程所屬公司
        會把監造方寫的公文歸給營造廠、自己反而看不到（2026-12-01 審查 #2），所以照原本的預設公司。
        """
        Company = self.env['res.company']
        if not project_id or self.env.user.share:
            return Company
        company = self.env['project.project'].browse(project_id).sudo().company_id
        return company if company in self.env.companies else Company

    @api.model
    def _default_company_id(self):
        """新公文「所屬公司」的預設值：帳號設了代操作公司、而且這次有勾那家 → 它；否則目前公司。"""
        acting = self.env.user._office_acting_company()
        return acting if acting and acting in self.env.companies else self.env.company

    @api.model
    def _company_for_new_doc(self, project_id):
        """沒指定所屬公司時要歸的公司（空＝照欄位預設）。

        1. 帳號設了代操作公司（res.users.office_acting_company_id，2026-12-02）、而且它在這次可用的公司
           （env.companies）裡 → 歸它，不看工程掛在哪家公司底下。後台沒勾那家公司時不歸它，免得存檔後讀不到
           自己建的單；手機頁的請求沒有公司選單，可用公司＝帳號全部的允許公司（我們的庫都沒裝 website）。
        2. 否則照工程所屬公司的規則（_project_company_for_new_doc）。
        """
        acting = self.env.user._office_acting_company()
        if acting and acting in self.env.companies:
            return acting
        return self._project_company_for_new_doc(project_id)

    @api.onchange('project_id')
    def _onchange_project_id_company(self):
        """後台新增公文：選了工程就帶該歸的公司（同上規則）。已存在的公文不改（改公司會重編收發文號）。"""
        if self._origin.id or not self.project_id:
            return
        company = self._company_for_new_doc(self.project_id.id)
        if company:
            self.company_id = company

    @api.model_create_multi
    def create(self, vals_list):
        scope = self._acting_contractor_company()
        uploads = []
        for vals in vals_list:
            uploads.append(self._pop_pdf_upload(vals))
            if scope is not None:
                vals['company_id'] = scope.id       # 營造方建立的一律是自己的公司
            elif not vals.get('company_id'):
                company = self._company_for_new_doc(vals.get('project_id'))
                if company:
                    vals['company_id'] = company.id
            if vals.get('reply_deadline') and 'state' not in vals:
                vals['state'] = STATE_PENDING       # 有辦理期限的新公文預設待辦
        docs = super().create(vals_list)
        for doc, upload in zip(docs, uploads):
            doc._attach_pdf_upload(upload)
        # 收發文號：沒有帶號進來的才取（匯入舊資料時可以自己帶）；發文沒填文號時順便帶發文字號
        docs.filtered(lambda doc: not doc.register_no)._assign_register_no(fill_doc_number=True)
        # 核心在建立時會把沒給值的多筆關聯欄位先快取成「空的」，連這個計算欄位也是；同一個交易裡緊接著
        # 掛上的附件（手機新增公文就是這樣）會因此讀不到。清掉，下次讀才現查
        docs.invalidate_recordset(['attachment_ids', 'attachment_count'])
        return docs

    def write(self, vals):
        upload = self._pop_pdf_upload(vals)
        if upload:
            self._attach_pdf_upload(upload)
        if 'company_id' in vals and self._acting_contractor_company() is not None:
            raise AccessError('營造方帳號不能更改公文的所屬公司。')
        renumber = self.browse()
        if not self.env.context.get(REGISTER_ASSIGN_CONTEXT) and ('direction' in vals or 'company_id' in vals):
            # 收文號、發文號是兩條序號，各家公司也各自編：換了收發文或公司，原本的號就不是這一條的了
            renumber = self.filtered(lambda doc: doc.register_no and (
                ('direction' in vals and vals['direction'] != doc.direction)
                or ('company_id' in vals and vals['company_id'] != doc.company_id.id)))
            # 先清掉舊號再換：不然換過去的那一刻可能和另一條序號上已經有的號相同，撞到唯一約束
            renumber.sudo().with_context(**{REGISTER_ASSIGN_CONTEXT: True}).write({'register_no': False})
        result = super().write(vals)
        renumber._assign_register_no()
        return result

    # ── 電子公文 PDF 帶欄位 ──────────────────────────────────────────────
    @api.model
    def _pop_pdf_upload(self, vals):
        """把表單上傳區的暫存值從 vals 拿掉（不是儲存欄位），回傳 (檔名, base64 內容) 或 None。"""
        data = vals.pop('import_pdf', None)
        name = vals.pop('import_pdf_name', None)
        vals.pop('import_pdf_hint', None)
        return (name or PDF_DEFAULT_ATTACHMENT_NAME, data) if data else None

    def _attach_pdf_upload(self, upload):
        """表單上傳的 PDF 存成這筆公文的附件（以使用者本人的權限建）。"""
        if upload:
            self.ensure_one()
            self.env['ir.attachment'].create({
                'name': upload[0], 'datas': upload[1], 'type': 'binary', 'res_model': self._name, 'res_id': self.id})

    @api.model
    def _pdf_autofill(self, raw, current=None, direction=None):
        """讀電子公文 PDF，回傳要帶入的欄位值。已經有值的欄位（current 裡為真值）不覆蓋。

        raw：PDF 的位元組；current：目前表單上各欄位的值；direction：收發文（發文時機關欄放受文者）。
        回傳 {'status', 'values'（欄位名→值；doc_date 是 date）, 'kept'（抽到但因已有值而沒帶的欄位名）, 'message'}。
        不丟例外：任何讀不出來都是空的 values 加一句提示。
        """
        current = current or {}
        result = pdf.read_official_doc_pdf(raw)
        fields_found = dict(result['fields'])
        if direction == DIRECTION_OUTGOING:
            fields_found['organization'] = fields_found.get('recipient')
        found = {name: fields_found[name] for name in PDF_AUTOFILL_LABELS if fields_found.get(name)}
        values = {name: value for name, value in found.items() if not current.get(name)}
        kept = [name for name in found if name not in values]
        if result['status'] != pdf.STATUS_OK:
            message = PDF_STATUS_MESSAGES[result['status']]
        elif not found:
            message = PDF_NOTHING_FOUND
        elif not values:
            message = PDF_ALL_KEPT
        else:
            filled = '、'.join(PDF_AUTOFILL_LABELS[name] for name in PDF_AUTOFILL_LABELS if name in values)
            if kept:
                message = PDF_FILLED_KEPT % (filled, '、'.join(PDF_AUTOFILL_LABELS[name] for name in kept))
            else:
                message = PDF_FILLED % filled
        return {'status': result['status'], 'values': values, 'kept': kept, 'message': message}

    @api.onchange('import_pdf')
    def _onchange_import_pdf(self):
        """後台表單：上傳 PDF 後自動帶欄位。只填空的欄位；新單的公文日期預設是今天，視為沒填。"""
        if not self.import_pdf:
            self.import_pdf_hint = False
            return
        if len(self.import_pdf) > pdf.MAX_PDF_BYTES * 4 // 3 + 4:       # base64 比原檔大約 4/3，太大就不解碼
            self.import_pdf_hint = PDF_STATUS_MESSAGES[pdf.STATUS_TOO_LARGE]
            return
        try:
            raw = base64.b64decode(self.import_pdf)
        except (binascii.Error, ValueError):
            raw = b''
        current = {name: self[name] for name in PDF_AUTOFILL_LABELS}
        if not self._origin and self.doc_date == local_today():
            current['doc_date'] = False
        result = self._pdf_autofill(raw, current, self.direction)
        for name, value in result['values'].items():
            self[name] = value
        self.import_pdf_hint = result['message']

    # ── 收發文號 ──────────────────────────────────────────────────────
    def _register_basis_date(self):
        """這份公文算哪一年的：收文看收文日期（沒有才看公文日期），發文看公文日期。"""
        self.ensure_one()
        if self.direction == DIRECTION_INCOMING and self.receive_date:
            return self.receive_date
        return self.doc_date or local_today()

    @api.model
    def _register_sequence(self, company, direction):
        """這家公司這個方向（收文／發文）的序號；沒有就建一支。

        以 sudo 查與建：前台帳號沒有序列的權限，而取號本身不會帶出任何資料。
        序列用「日期區間」：每個年度一段，新的一年從 1 起（核心在第一次用到某一年時自動開那一段）。
        不放在模組的 data 檔：各家公司各一支、用到才建，也就沒有「升級把計數器重置」的問題。
        已知限制：同一家公司第一次取號時若兩個請求同時進來，可能各建一支；只會發生在那家公司的第一份公文。
        """
        Sequence = self.env['ir.sequence'].sudo()
        code = REGISTER_SEQUENCE_CODES[direction]
        sequence = Sequence.search([('code', '=', code), ('company_id', '=', company.id)], order='id', limit=1)
        if not sequence:
            sequence = Sequence.create({
                'name': '公文%s（%s）' % (REGISTER_LABELS[direction], company.sudo().name),
                'code': code, 'company_id': company.id, 'implementation': 'standard',
                'padding': REGISTER_SERIAL_DIGITS, 'number_increment': 1, 'use_date_range': True,
            })
        return sequence

    def _assign_register_no(self, fill_doc_number=False):
        """替這些公文取收發文號，照日期先後。

        fill_doc_number：發文沒填文號、而且公司有設發文代字時，順便帶發文字號「○○字第1150001號」
        （只在新建時做；補號與重新取號不動人填的文號）。寫入用 sudo：號是系統給的，建立者不一定有寫入權。
        """
        for doc in self.sorted(lambda d: (d._register_basis_date(), d.id)):
            basis = doc._register_basis_date()
            serial = doc._register_sequence(doc.company_id, doc.direction).next_by_id(sequence_date=basis)
            number = '%0*d%s' % (ROC_YEAR_DIGITS, basis.year - ROC_YEAR_OFFSET, serial)
            vals = {'register_no': number}
            if fill_doc_number and doc.direction == DIRECTION_OUTGOING and not doc.doc_number:
                prefix = (doc.company_id.sudo().official_doc_prefix or '').strip()
                if prefix:
                    vals['doc_number'] = OUTGOING_NUMBER_FORMAT % (prefix, number)
            doc.sudo().with_context(**{REGISTER_ASSIGN_CONTEXT: True}).write(vals)

    @api.model
    def _backfill_register_no(self):
        """還沒有收發文號的既有公文補號（1.5.0 的 migration 用），回傳補了幾筆。
        每家公司、收文與發文各自照日期先後編；文號（人填的字號）不動。"""
        docs = self.sudo().with_context(active_test=False).search([('register_no', '=', False)])
        docs._assign_register_no()
        return len(docs)

    @api.constrains('doc_date', 'receive_date')
    def _check_dates(self):
        for doc in self:
            if doc.receive_date and doc.doc_date and doc.receive_date < doc.doc_date:
                raise ValidationError('收文日期不能早於公文日期。')

    # ── 動作 ──────────────────────────────────────────────────────────────
    def action_mark_done(self):
        self.write({'state': STATE_DONE})

    def action_mark_pending(self):
        self.write({'state': STATE_PENDING})

    def action_mark_filed(self):
        self.write({'state': STATE_FILED})

    # ── 最近收文（公司儀表板的「重要訊息」）────────────────────────────────
    @api.model
    def _office_recent_incoming_domain(self, days):
        """含今天往回 days 天內收到的收文：有填收文日期看收文日期，沒填看公文日期。"""
        since = local_today() - timedelta(days=days - 1)
        return [('direction', '=', DIRECTION_INCOMING),
                '|', ('receive_date', '>=', since),
                '&', ('receive_date', '=', False), ('doc_date', '>=', since)]

    @api.model
    def _office_recent_incoming(self, days=RECENT_INCOMING_DAYS, limit=RECENT_INCOMING_LIMIT, extra_domain=None):
        """最近收到的公文（以呼叫者自己的權限讀），依收到的日期新的在前。

        extra_domain：再加的條件（例：只看某個工程）；清單與件數都照這個條件。
        回傳 {'today', 'days', 'count'（不受 limit 影響）, 'items': [{'id', 'subject', 'organization', 'doc_number',
              'day'（收到的日期 ISO；沒填收文日期就是公文日期）, 'is_today', 'state', 'state_label',
              'reply_deadline'（ISO 或 False）, 'project_name'}]}
        """
        today = local_today()
        domain = self._office_recent_incoming_domain(days) + list(extra_domain or [])
        state_labels = dict(STATE_SELECTION)
        # 先全部找出來再照「收到的日期」排（公文日期很舊、這幾天才收到的不能被排到後面截掉）；
        # 筆數受天數限制，不會大
        found = self.search(domain).sorted(key=lambda doc: (doc.receive_date or doc.doc_date, doc.id), reverse=True)
        docs = found[:limit]
        # 公文讀得到，不代表它掛的工程也讀得到（公文看的是所屬公司）：工程名稱只給呼叫者自己讀得到的
        project_ids = docs.sudo().project_id.ids
        readable = self.env['project.project'].browse()
        if project_ids:
            try:
                readable = self.env['project.project'].with_context(active_test=False).search(
                    [('id', 'in', project_ids)])
            except AccessError:
                pass
        project_names = {project.id: project.name or '' for project in readable}
        items = []
        for doc in docs:
            day = doc.receive_date or doc.doc_date
            items.append({
                'id': doc.id,
                'subject': doc.subject,
                'organization': doc.organization or '',
                'doc_number': doc.doc_number or '',
                'day': day.isoformat(),
                'is_today': day == today,
                'state': doc.state,
                'state_label': state_labels.get(doc.state, ''),
                'reply_deadline': doc.reply_deadline.isoformat() if doc.reply_deadline else False,
                'project_name': project_names.get(doc.sudo().project_id.id, ''),
            })
        return {'today': today.isoformat(), 'days': days, 'count': len(found), 'items': items}

    # ── 搜尋（後台總表與手機頁共用一份條件）────────────────────────────────
    @api.model
    def _search_domain(self, keyword=None, date_from=None, date_to=None, direction=None, state=None):
        """搜尋條件：關鍵字（主旨、文號、機關任一含有；空白隔開的多個詞要全部符合）、公文日期起迄、收發文、辦理狀態。"""
        domain = []
        for word in (keyword or '').split():
            domain += ['|'] * (len(KEYWORD_FIELDS) - 1)
            domain += [(name, 'ilike', word) for name in KEYWORD_FIELDS]
        if date_from:
            domain.append(('doc_date', '>=', date_from))
        if date_to:
            domain.append(('doc_date', '<=', date_to))
        if direction in dict(DIRECTION_SELECTION):
            domain.append(('direction', '=', direction))
        if state in dict(STATE_SELECTION):
            domain.append(('state', '=', state))
        return domain


class ResUsers(models.Model):
    _inherit = 'res.users'

    def _office_portal_doc_company_ids(self, company_ids):
        """前台的公文規則（security/office_rules.xml）用：company_ids 之中，這個前台帳號可以看公文的公司。

        * 監造方（不是營造方）：只留不是營造廠的公司。允許公司裡有營造廠時（例：為了看到營造廠名下的工程），
          那家營造廠的公文仍看不到——同一個工程上的監造與營造廠彼此看不到對方的公文
          （淞源權限審查 low #5；後台的監造方角色帳號由 rule_scope 同樣只看監造公司的）。
        * 營造方：照 company_ids，範圍另由 construction_company_dashboard 的 rule_scope 收窄成自己的範圍公司。
        """
        self.ensure_one()
        if self._dash_is_contractor_side():
            return list(company_ids)
        companies = self.env['res.company'].sudo().browse(company_ids)
        return [company.id for company in companies if not self._dash_company_is_contractor(company)]
