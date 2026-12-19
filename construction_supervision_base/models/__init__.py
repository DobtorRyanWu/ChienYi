# -*- coding: utf-8 -*-

from . import res_company
from . import ir_sequence  # 單號依單據所屬工程的公司取號（2026-11-16）
from . import res_users  # 新架構：組織身分欄位
from . import mail_thread  # 通知不因作者無 email 而崩潰
from . import supervision_project
from . import supervision_project_suspension  # 工程停工紀錄（2026-12-20）
from . import supervision_project_member
from . import project_task
from . import project_task_version
from . import supervision_document_category
from . import supervision_folder  # 工程檔案資料夾（必須排在 supervision_document 之前）
from . import supervision_document
from . import supervision_attachment_mixin  # 附件自動歸類（各業務模組 _inherit 掛載）
from . import product_product
from . import res_partner  # 系統帳號 OdooBot 改名「系統」
from . import relational_input_guard  # 呼叫端給的關聯 id 不能拿來以 sudo 讀資料（合約 §0b-23，線 H）
from . import company_rule_write_guard  # S3 全域公司規則的寫入面：改工程／父單後再檢查、有工程的單不能變沒有工程（S3 fix1）
from . import access_switch  # 權限開關表（等級 × 功能，2026-12-10）
from . import access_gate    # 開關表的把關點：增改刪、選單
