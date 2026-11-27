# -*- coding: utf-8 -*-
"""18.0.1.0.3：清掉對不到記錄的協作操作列；掛錯公司的資料夾只列出不動（2026-11-28，A4／A1）。

* 協作操作列（spreadsheet.oca.revision）用整數 res_id 指向試算表／模板／儀表板，沒有外鍵。
  刪掉記錄時若沒連帶清（D4 修好之前刪的），就留下永遠對不到的操作列。只清「對不到記錄」的，對得到的不動。
* 子資料夾與上層資料夾公司不同（兩邊都有填）的，可能是改掛前留下的錯位資料：只寫進 log，不自動改——
  該歸哪一家要人決定。
"""
import logging

_logger = logging.getLogger(__name__)

# 操作列的 model 名稱 → 對應資料表（只處理本模組知道的三種；別的模型的操作列一律不動）
REVISION_TARGET_TABLES = {
    'spreadsheet.spreadsheet': 'spreadsheet_spreadsheet',
    'spreadsheet.workspace.template': 'spreadsheet_workspace_template',
    'spreadsheet.dashboard': 'spreadsheet_dashboard',
}


def _table_exists(cr, table):
    cr.execute('SELECT to_regclass(%s)', [table])
    return cr.fetchone()[0] is not None


def migrate(cr, version):
    removed = 0
    for model_name, table in REVISION_TARGET_TABLES.items():
        if not _table_exists(cr, table):
            continue    # 儀表板模組沒裝的庫：沒有那張表，也不會有那種操作列
        cr.execute(
            'DELETE FROM spreadsheet_oca_revision r WHERE r.model = %%s '
            'AND NOT EXISTS (SELECT 1 FROM %s t WHERE t.id = r.res_id)' % table, [model_name])
        removed += cr.rowcount
    _logger.info('spreadsheet_workspace 18.0.1.0.3：清掉對不到記錄的協作操作列 %s 筆', removed)

    cr.execute("""
        SELECT child.id, child.company_id, parent.id, parent.company_id
          FROM spreadsheet_workspace_folder child
          JOIN spreadsheet_workspace_folder parent ON parent.id = child.parent_id
         WHERE child.company_id IS NOT NULL AND parent.company_id IS NOT NULL
           AND child.company_id <> parent.company_id
    """)
    for child_id, child_company, parent_id, parent_company in cr.fetchall():
        _logger.warning(
            'spreadsheet_workspace 18.0.1.0.3：資料夾 %s（公司 %s）與上層資料夾 %s（公司 %s）公司不同，未自動處理，請人工確認',
            child_id, child_company, parent_id, parent_company)
