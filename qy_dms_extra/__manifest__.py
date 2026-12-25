# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
{
    'name': '文件補強（垃圾桶、請求文件、附件自動歸檔）',
    'version': '18.0.1.4.0',
    'category': 'Productivity/Documents',
    'assets': {
        'web.assets_backend': [
            'qy_dms_extra/static/src/**/*',
        ],
    },
    'summary': '在「文件」App 補上付費版才有的垃圾桶、請求文件、各 App 附件自動進指定資料夾的集中設定',
    'description': """
接在現成的文件模組（dms）上補四塊（程式自己寫）：

* 直接上傳：不必先選資料夾，沒選就放進「未分類」；大檔切段上傳，單檔上限預設 2 GB，有進度；
  圖片、影片、錄音可直接預覽播放；同名自動加編號。

* 垃圾桶：刪除檔案／資料夾先進垃圾桶，可還原；超過設定天數由排程自動清除。
* 請求文件：向某位內部使用者發出「請上傳某份文件」，指派活動與到期日，對方上傳後變成真正的檔案；
  也可以對外部聯絡人發請求：產生帶權杖的上傳網址（不用登入、只能用一次、會過期、可撤銷），按鈕確認後才寄信。
* 附件自動歸檔：一頁集中設定「哪個模型的附件自動複製一份進哪個資料夾、貼哪些標籤」。
""",
    'author': 'QYTech',
    'license': 'LGPL-3',
    'depends': ['dms', 'mail'],
    'data': [
        'security/qy_dms_extra_security.xml',
        'security/ir.model.access.csv',
        'data/qy_dms_extra_data.xml',
        'data/qy_dms_extra_mail.xml',
        'views/qy_dms_file_request_views.xml',
        'views/qy_dms_external_upload_templates.xml',
        'views/qy_dms_trash_views.xml',
        'views/qy_dms_attachment_rule_views.xml',
        'views/qy_dms_actions_views.xml',
        'views/res_config_settings_views.xml',
        'views/qy_dms_extra_menus.xml',
    ],
    'demo': ['demo/qy_dms_extra_demo.xml'],
    'post_init_hook': 'post_init_hook',
    'installable': True,
}
