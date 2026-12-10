# -*- coding: utf-8 -*-
"""營造廠主管與後台角色帳號對「選裝模組」裡白名單模型的讀取 ACL（合約 §0b-10、§3.2）。

security/ir.model.access.csv 只能引用本模組依賴範圍內的模型；白名單裡有模型落在本模組沒依賴、
各租戶不一定裝的模組（日誌人機明細在 construction_equipment、成本分析在 construction_cost_analysis）。
這種模型改在每次安裝／升級本模組時（data 的 security/optional_access.xml 呼叫），依 registry 有沒有這個模型建立 ACL：
帶本模組的 xmlid → 升級時保留、移除本模組時一併刪除；那個模組沒裝就不建。

那個模組比本模組晚裝時：靠下面 ir.model.data._process_end 的覆寫補上——核心在每次模組安裝／升級流程的最後
呼叫它，這時所有模組都載入完了。2026-11-25 以前沒有這一段，要等下次升級本模組才補；示範站與正式站都是
公文模組（construction_office）後裝，營造廠主管與後台角色帳號的公文、行事曆因此整個無權限。
"""
from collections import defaultdict

from odoo import api, models

from odoo.addons.construction_supervision_base.models import access_features as af
from odoo.addons.construction_supervision_base.models.access_switch import OVERRIDE_ALLOW, PERM_FIELDS

MODULE = 'construction_company_dashboard'
MANAGER_GROUP_XMLID = f'{MODULE}.group_contractor_manager'
ROLE_MANAGER_GROUP_XMLID = f'{MODULE}.group_role_manager'
# 群組 → 標籤前綴（ACL 名稱用）
GROUP_LABELS = {
    MANAGER_GROUP_XMLID: '營造廠主管',
    ROLE_MANAGER_GROUP_XMLID: '後台角色帳號',
}

# (模型, ACL 的 xmlid 名稱, 群組)；xmlid 名稱與 ir.model.access.csv 同一命名
OPTIONAL_READ_ACCESS = (
    ('daily.log.man.machine.detail', 'access_cm_daily_log_man_machine_detail', MANAGER_GROUP_XMLID),
    ('daily.log.man.machine.detail', 'access_role_daily_log_man_machine_detail', ROLE_MANAGER_GROUP_XMLID),
    # 成本分析（S1，2026-11-10）：只給角色帳號；營造廠主管照舊沒有（rule_scope 對它也拒）
    ('cost.analysis', 'access_role_cost_analysis', ROLE_MANAGER_GROUP_XMLID),
    ('cost.analysis.line', 'access_role_cost_analysis_line', ROLE_MANAGER_GROUP_XMLID),
    # 送審管制（construction_review，選裝；淞源 C5，2026-11-12）：期限待辦要讀它的限定提送日
    ('supervision.plan.control', 'access_cm_plan_control', MANAGER_GROUP_XMLID),
    ('supervision.plan.control', 'access_role_plan_control', ROLE_MANAGER_GROUP_XMLID),
    # 公文（construction_office，選裝；淞源 C10，2026-11-12）：營造廠主管用手機查、角色帳號後台也查；
    # 讀得到哪些由 rule_scope.COMPANY_OWNED_LEVEL 決定（所屬公司＝自己的公司）
    ('construction.official.doc', 'access_cm_official_doc', MANAGER_GROUP_XMLID),
    ('construction.official.doc', 'access_role_official_doc', ROLE_MANAGER_GROUP_XMLID),
    # 行事曆事項（construction_office；淞源 C7）：同公文
    ('construction.calendar.event', 'access_cm_calendar_event', MANAGER_GROUP_XMLID),
    ('construction.calendar.event', 'access_role_calendar_event', ROLE_MANAGER_GROUP_XMLID),
    # A1（2026-11-26）：角色帳號後台開現場資料——人機項目主檔（construction_equipment）、送審管制（construction_review）。
    # 只給角色帳號；讀得到哪些由 rule_scope.ROLE_PROJECT_LEVEL 決定
    ('daily.log.man.machine', 'access_role_daily_log_man_machine', ROLE_MANAGER_GROUP_XMLID),
    ('supervision.review.application', 'access_role_review_application', ROLE_MANAGER_GROUP_XMLID),
    # 2026-11-28 使用者定：只用電腦的營造廠主管也看得到材料送審（前台營造帳號本來就有 construction_review 給的 ACL）；
    # 範圍照工程（rule_scope.PROJECT_LEVEL）
    ('supervision.review.application', 'access_cm_review_application', MANAGER_GROUP_XMLID),
    # 人員機具設定（construction_equipment）：人機紀錄的顯示名稱要讀它的名稱；範圍見 rule_scope.ROLE_REFERENCE_BY_ALLOWED_COMPANY
    ('personnel.type', 'access_role_personnel_type', ROLE_MANAGER_GROUP_XMLID),
    # A3（2026-11-27）：設定類清單。價格庫（construction_price_library，選裝）：讀得到自己公司的
    # （rule_scope.ROLE_OWN_COMPANY_LEVEL）；參觀帳號授權（construction_office）：照工程範圍（rule_scope.ROLE_PROJECT_LEVEL）
    ('price.library.category', 'access_role_price_library_category', ROLE_MANAGER_GROUP_XMLID),
    ('price.library.item', 'access_role_price_library_item', ROLE_MANAGER_GROUP_XMLID),
    ('price.library.item.history', 'access_role_price_library_item_history', ROLE_MANAGER_GROUP_XMLID),
    ('price.library.item.source', 'access_role_price_library_item_source', ROLE_MANAGER_GROUP_XMLID),
    ('construction.visit.grant', 'access_role_visit_grant', ROLE_MANAGER_GROUP_XMLID),
)

# ── 權限開關表段 3（2026-12-10）：別家公司的人在表上開了的，群組的存取權跟著有 ─────────────────────────────
# 群組 → (ACL xmlid 名稱裡的代號, 這個群組的人在表上是哪幾欄)。角色帳號兩方老闆主管共用一個群組，取四欄的聯集；
# 真正的把關在表（construction_supervision_base access_gate._check_access）與範圍規則（rule_scope._dash_switch_write_domain），
# 兩層都查表——這裡只是讓核心的存取權不先擋掉。
SWITCH_ACL_PREFIX = 'access_switch_'
SWITCH_ACL_GROUPS = {
    ROLE_MANAGER_GROUP_XMLID: ('role', frozenset({
        (af.SIDE_SUPERVISION, af.TIER_BOSS), (af.SIDE_SUPERVISION, af.TIER_MANAGER),
        (af.SIDE_CONTRACTOR, af.TIER_BOSS), (af.SIDE_CONTRACTOR, af.TIER_MANAGER)})),
    MANAGER_GROUP_XMLID: ('cm', frozenset({(af.SIDE_CONTRACTOR, af.TIER_MANAGER)})),
}
ROLE_READ_BOTH = 'both'     # access_features：原本的角色帳號白名單就讀得到的功能（讀取權照舊由 OPTIONAL_READ_ACCESS 等給）


class IrModelAccess(models.Model):
    _inherit = 'ir.model.access'

    @api.model
    def _dash_sync_optional_manager_access(self):
        """建立（或更新）選裝模組模型的 1,0,0,0 讀取 ACL；回傳建好的 ACL。"""
        data_list = []
        for model_name, xml_name, group_xmlid in OPTIONAL_READ_ACCESS:
            model = self.env['ir.model']._get(model_name)
            if not model:
                continue
            group = self.env.ref(group_xmlid)
            data_list.append({
                'xml_id': f'{MODULE}.{xml_name}',
                'noupdate': False,
                'values': {
                    'name': f'{GROUP_LABELS[group_xmlid]} 讀 {model.name}',
                    'model_id': model.id,
                    'group_id': group.id,
                    'perm_read': True,
                    'perm_write': False,
                    'perm_create': False,
                    'perm_unlink': False,
                },
            })
        if not data_list:
            return self.browse()
        return self.sudo()._load_records(data_list, update=True)

    @api.model
    def _access_switch_opened(self):
        """{(群組 xmlid, 功能 key): 表上開了的動作}：兩個群組各自那幾欄的聯集＋群組裡帳號的「另外開啟」，都不超過固定規則。"""
        Switch = self.env['construction.access.switch'].sudo()
        rows = Switch.search([('tier', 'in', (af.TIER_BOSS, af.TIER_MANAGER))])
        allows = self.env['construction.access.override'].sudo().search([('mode', '=', OVERRIDE_ALLOW)])
        opened = defaultdict(set)
        for group_xmlid, (_code, columns) in SWITCH_ACL_GROUPS.items():
            for row in rows:
                feature = af.FEATURE_BY_KEY.get(row.feature)
                if (row.side, row.tier) not in columns or feature is None or feature.surface != af.SURFACE_BACKEND:
                    continue
                cap = af.tier_cap(feature, row.tier)
                opened[(group_xmlid, row.feature)].update(
                    op for op, field in PERM_FIELDS.items() if row[field] and op in cap)
            for override in allows:
                feature = af.FEATURE_BY_KEY.get(override.feature)
                user = override.user_id
                if feature is None or feature.surface != af.SURFACE_BACKEND or not user.has_group(group_xmlid):
                    continue
                column = user._access_column()
                if column in columns and override.operation in af.tier_cap(feature, column[1]):
                    opened[(group_xmlid, override.feature)].add(override.operation)
        # 「查」沒開的，其餘動作也不算（表上也是這樣算：看不到就不能做）
        return {key: ops for key, ops in opened.items() if af.OP_READ in ops}

    @api.model
    def _access_switch_desired(self):
        """{ACL xmlid 名稱: (模型名, 群組 xmlid, {perm_*: bool})}——表上開了才有，全關的不列（＝要刪）。

        明細列的增、刪跟著「改」（與表的算法同一套：access_switch._table_op）。「查」只替原本白名單設計外的功能補
        （role_read 是 both 的功能，角色帳號讀得到哪些模型本來就有一套；不在這裡多給，換版前後讀取權才不變）。
        """
        Switch = self.env['construction.access.switch'].sudo()
        children = Switch._child_models()
        opened = self._access_switch_opened()
        desired = {}
        for model_name, feature_key in Switch._model_features().items():
            feature = af.FEATURE_BY_KEY[feature_key]
            for group_xmlid, (code, _columns) in SWITCH_ACL_GROUPS.items():
                ops = opened.get((group_xmlid, feature_key))
                if not ops:
                    continue
                write = af.OP_WRITE in ops
                perms = {
                    'perm_read': feature.role_read != ROLE_READ_BOTH,
                    'perm_create': write if model_name in children else af.OP_CREATE in ops,
                    'perm_write': write,
                    'perm_unlink': write if model_name in children else af.OP_UNLINK in ops,
                }
                if any(perms.values()):
                    desired[f"{SWITCH_ACL_PREFIX}{code}_{model_name.replace('.', '_')}"] = (
                        model_name, group_xmlid, perms)
        return desired

    @api.model
    def _access_switch_sync(self):
        """讓 access_switch_* 這批 ACL 和表一致：多的刪、少的建、值不同的改。可重跑。

        xmlid 標成 noupdate：模組升級收尾（_process_end）只清 noupdate 為否、這次沒載入的紀錄，這批是程式依表建的，不能被當成過時資料刪掉。
        """
        result = super()._access_switch_sync()
        desired = self._access_switch_desired()
        Data = self.env['ir.model.data'].sudo()
        existing = {data.name: data for data in Data.search([
            ('module', '=', MODULE), ('model', '=', 'ir.model.access'), ('name', '=like', SWITCH_ACL_PREFIX + '%')])}
        stale = self.sudo().browse([data.res_id for name, data in existing.items() if name not in desired]).exists()
        if stale:
            stale.unlink()      # 核心刪紀錄時連 xmlid 一起刪
        for name, (model_name, group_xmlid, perms) in desired.items():
            acl = self.sudo().browse(existing[name].res_id).exists() if name in existing else self.browse()
            if acl:
                if any(acl[field] != value for field, value in perms.items()):
                    acl.write(perms)
                continue
            model = self.env['ir.model']._get(model_name)
            group = self.env.ref(group_xmlid, raise_if_not_found=False)
            if not model or not group:
                continue
            acl = self.sudo().create(dict(perms, name=f'權限開關表：{GROUP_LABELS[group_xmlid]} {model.name}',
                                          model_id=model.id, group_id=group.id))
            if name in existing:
                existing[name].write({'res_id': acl.id})
            else:
                Data.create({'module': MODULE, 'name': name, 'model': 'ir.model.access', 'res_id': acl.id,
                             'noupdate': True})
        return result


class IrModelData(models.Model):
    _inherit = 'ir.model.data'

    @api.model
    def _process_end(self, modules):
        """任何模組安裝／升級完都把選裝模組的讀取 ACL 補齊（見檔頭）。可重跑：已經有的只會照同樣的值再寫一次。"""
        result = super()._process_end(modules)
        if modules:
            self.env['ir.model.access']._dash_sync_optional_manager_access()
            self.env['ir.model.access']._access_switch_sync()   # 權限開關表段 3（模型、功能歸屬可能因這次安裝而變）
        return result
