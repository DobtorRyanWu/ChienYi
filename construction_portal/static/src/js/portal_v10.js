/**
 * ChienYi Portal v10 — vanilla JS 互動
 * 不用 OWL、不用 jQuery、不需要 build 工具
 *
 * 使用 readyState 檢查：如果 DOM 還在載入就等，已載入就直接執行。
 * 這樣無論 Odoo asset bundle 何時執行都能正確綁定事件。
 */
(function () {
    'use strict';

    // === 外觀：按「上一頁／下一頁」回來的畫面是瀏覽器暫存的舊畫面（不會再問伺服器），皮膚可能還停在切換前那一款（2026-12-24）===
    // 伺服器在皮膚管得到的頁寫 <html data-skin-scope="1">。這種頁正常載入時，把伺服器給的皮膚記下來；
    // 用上一頁／下一頁回來（或整頁從暫存還原）時，記下的跟畫面上的不一樣＝這一頁是舊的 → 重新抓一次。
    // 重新抓用 GET（location.replace），不用 reload()：上一頁如果是表單送出的結果，reload 會跳「要不要重送表單」。
    // 剛重新抓過的那一頁不再比（SKIN_REFETCH 記著它的網址），所以不管瀏覽器怎麼回報載入方式都不會一直重載。
    // 「目前是哪一款」記在 localStorage：同一個瀏覽器的每個分頁共用，在別的分頁換了皮膚，這個分頁按上一頁也知道。
    // 「剛重新抓過」的記號記在 sessionStorage：只管這個分頁。
    var SKIN_KEY = 'cy_skin_now';
    var SKIN_REFETCH = 'cy_skin_refetch';
    // 太舊的瀏覽器不套皮膚（2026-12-24）：五款皮膚的樣式用到 :has()（iOS 15.4、Chrome 105 以後才認得）。
    // 不認得的瀏覽器只會套到一半，所以一律當作原版：<head> 裡那一小段（views/portal_skin_templates.xml）已經在畫面出來之前
    // 把 data-skin 拿掉，這裡是同一個判斷——保險再拿一次，並給主選單「外觀」用（不給選、只說明原因）。帳號裡存的那一款不動。
    function skinsSupported() {
        try { return !!(window.CSS && CSS.supports && CSS.supports('selector(:has(*))')); } catch (e) { return false; }
    }
    if (!skinsSupported()) document.documentElement.removeAttribute('data-skin');
    function skinStore(box, key, value) {
        try {
            var store = window[box];
            if (value === undefined) return store.getItem(key);
            if (value === null) { store.removeItem(key); } else { store.setItem(key, value); }
        } catch (e) { /* 存不了（無痕模式的限制等）就不比 */ }
        return null;
    }
    function rememberSkin(code) { skinStore('localStorage', SKIN_KEY, code || ''); }
    (function keepSkinInStep() {
        var root = document.documentElement;
        if (!root.hasAttribute('data-skin-scope')) return;
        var here = window.location.pathname + window.location.search;
        function shown() { return root.getAttribute('data-skin') || ''; }
        // 這一頁上有還沒送出的東西（打到一半的字、改過的選項、選好的檔、待上傳的照片）就不重新抓（2026-12-25 審查重現）：
        // 瀏覽器暫存還原的舊畫面是連內容一起留著的，重新抓會把它們清掉。寧可這一頁先停在切換前那一款、內容留著；
        // 送出或換頁之後，下一次正常載入就會跟上。程式自己預填過的欄位也會被當成「有內容」——只是那一頁不重抓，不會丟東西。
        // 表單裡的按鈕（有／無、缺失類型、合格／缺失）是把選的東西寫進隱藏欄位，而隱藏欄位的「目前值」跟「預設值」是同一個東西、
        // 比不出來（2026-12-25 複審重現：只按按鈕沒打字，內容照樣被清掉）。所以另外記「使用者在這一頁的表單裡動過手」。
        // 查詢用的表單（GET）不算：它的內容都在看得到的欄位裡，下面逐欄比得出來；表單裡的連結也不算（那是換頁）。
        var touchedForm = false;
        function noteFormTouch(e) {
            var el = e.target;
            if (touchedForm || !el || !el.closest) return;
            var form = el.closest('form');
            if (!form || (form.getAttribute('method') || '').toLowerCase() === 'get') return;
            if (e.type === 'click' && el.closest('a[href]')) return;
            touchedForm = true;
        }
        ['click', 'input', 'change'].forEach(function (name) { document.addEventListener(name, noteFormTouch, true); });
        function hasUnsentInput() {
            if (touchedForm) return true;
            var fields = document.querySelectorAll('input, textarea, select');
            for (var i = 0; i < fields.length; i++) {
                var el = fields[i], type = (el.type || '').toLowerCase(), k;
                if (type === 'hidden' || type === 'submit' || type === 'button' || type === 'reset' || type === 'image') continue;
                if (type === 'file') {
                    if (el.files && el.files.length) return true;
                } else if (type === 'checkbox' || type === 'radio') {
                    if (el.checked !== el.defaultChecked) return true;
                } else if (el.tagName === 'SELECT') {
                    // 沒有任何一項標成預設時，單選的下拉瀏覽器會自己選第一項：那不算使用者改過
                    var marked = false;
                    for (k = 0; k < el.options.length; k++) { if (el.options[k].defaultSelected) { marked = true; break; } }
                    for (k = 0; k < el.options.length; k++) {
                        var was = marked ? el.options[k].defaultSelected : (!el.multiple && k === 0);
                        if (el.options[k].selected !== was) return true;
                    }
                } else if (el.value !== el.defaultValue) {
                    return true;
                }
            }
            // 上傳頁的待上傳照片只存在這一頁的記憶體裡（首頁相機鈕帶進來的那張讀過一次就不在了）
            var grid = document.getElementById('photo_batch_grid');
            return !!(grid && grid.children.length);
        }
        function refetchIfStale() {
            var want = skinStore('localStorage', SKIN_KEY);
            if (want === null || want === shown()) return;
            if (hasUnsentInput()) return;
            skinStore('sessionStorage', SKIN_REFETCH, here);
            window.location.replace(here);
        }
        var navType = 'navigate';
        try {
            var entry = performance.getEntriesByType('navigation')[0];
            if (entry && entry.type) navType = entry.type;
        } catch (e) { /* 不支援就當作正常載入 */ }
        var justRefetched = skinStore('sessionStorage', SKIN_REFETCH) === here;
        skinStore('sessionStorage', SKIN_REFETCH, null);
        if (navType === 'back_forward' && !justRefetched) {
            refetchIfStale();
        } else {
            rememberSkin(shown());           // 正常載入：伺服器給的才是準的
        }
        window.addEventListener('pageshow', function (e) {
            if (e.persisted) refetchIfStale();
        });
    })();

    function initPortalV10() {
        // 只在 v10 app 頁面執行。
        // 例外（2026-12-24）：有皮膚的 Odoo 原生版面頁（工程列表、定位、帳號、連線及保安）也要跟著深色偏好——
        // 皮膚的深色有畫這幾頁（skins/skin_base.css 最後一段）；原版這幾頁本來就沒有深色，維持不套。
        if (!document.querySelector('.cy-v10-app')) {
            if (document.documentElement.hasAttribute('data-skin')) {
                try {
                    if (localStorage.getItem('cy_theme') === 'dark') {
                        document.documentElement.setAttribute('data-theme', 'dark');
                    }
                } catch (e) { /* 讀不到偏好就維持亮色 */ }
            }
            return;
        }

    // === Splash 顯示控制 ===
    // 顯示時機：
    //   1) 首次進入 session（新開分頁）
    //   2) 刷新頁面（含手機下拉重新整理 → navigation type = reload）
    //   3) 切換到不同工程（URL 中的 project_id 與上次不同）
    // 在同一工程內點選連結移動則不再顯示。
    var splash = document.querySelector('.cy-splash');
    if (splash) {
        var navType = 'navigate';
        try {
            var navEntry = performance.getEntriesByType('navigation')[0];
            if (navEntry && navEntry.type) { navType = navEntry.type; }
        } catch (e) { /* 不支援就當作 navigate */ }

        var splashSeen = false;
        try { splashSeen = sessionStorage.getItem('cy_splash_shown') === '1'; } catch (e) {}

        // 從 URL 抽工程 id：/construction/<id>/... 或 /my/construction/<id>/...
        var currentProjectId = null;
        var pidMatch = window.location.pathname.match(/\/construction\/(\d+)(?:\/|$)/);
        if (pidMatch) { currentProjectId = pidMatch[1]; }

        var lastProjectId = null;
        try { lastProjectId = sessionStorage.getItem('cy_last_project_id'); } catch (e) {}

        var projectChanged = currentProjectId && currentProjectId !== lastProjectId;

        if (navType === 'reload' || !splashSeen || projectChanged) {
            try { sessionStorage.setItem('cy_splash_shown', '1'); } catch (e) {}
            if (currentProjectId) {
                try { sessionStorage.setItem('cy_last_project_id', currentProjectId); } catch (e) {}
            }
        } else {
            splash.style.display = 'none';
        }
    }

    // === Dark Mode 切換按鈕 ===
    // 動態注入到 HUD avatar 旁邊，偏好存 localStorage。
    // 用 inline SVG（feather icons 風格）— 跨平台 100% 一致，避免 emoji/FA 版本差異
    (function setupThemeToggle() {
        var SVG_MOON = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
        var SVG_SUN = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>';

        function applyTheme(theme) {
            if (theme === 'dark') {
                document.documentElement.setAttribute('data-theme', 'dark');
            } else {
                document.documentElement.removeAttribute('data-theme');
            }
        }

        function getSaved() {
            try { return localStorage.getItem('cy_theme'); } catch (e) { return null; }
        }
        function save(theme) {
            try { localStorage.setItem('cy_theme', theme); } catch (e) {}
        }

        // 載入時套用儲存偏好
        var saved = getSaved();
        if (saved === 'dark') applyTheme('dark');

        // 已存在就不重複注入
        if (document.getElementById('cyThemeToggle')) return;

        var btn = document.createElement('button');
        btn.id = 'cyThemeToggle';
        btn.className = 'cy-theme-toggle';
        btn.type = 'button';
        btn.setAttribute('aria-label', '切換深色／亮色模式');

        function syncIcon() {
            var isDark = document.documentElement.getAttribute('data-theme') === 'dark';
            btn.innerHTML = isDark ? SVG_SUN : SVG_MOON;
            btn.title = isDark ? '切回亮色模式' : '切到深色模式';
        }
        syncIcon();

        btn.addEventListener('click', function () {
            var isDark = document.documentElement.getAttribute('data-theme') === 'dark';
            var next = isDark ? 'light' : 'dark';
            applyTheme(next);
            save(next);
            syncIcon();
        });

        // 只在 HUD avatar（=設定入口）存在時注入按鈕，貼在 avatar 左邊。
        // 沒 HUD 的頁面（如新增專案、工期展延）不顯示按鈕——
        // 以免按鈕「孤立飄在右上」與用戶 mental model 不符；
        // 偏好仍存 localStorage，回主頁可繼續切。
        var hudTop = document.querySelector('.cy-hud .cy-hud-top');
        var avatar = hudTop ? hudTop.querySelector('.cy-hud-avatar') : null;
        if (hudTop && avatar) {
            btn.classList.add('cy-theme-toggle--inhud');
            hudTop.insertBefore(btn, avatar);
        }
    })();

    // === 快速新增下拉 toggle ===
    var quickTrigger = document.getElementById('quickAddTrigger');
    var quickMenu = document.getElementById('quickAddMenu');
    if (quickTrigger && quickMenu) {
        // 選單項目：點擊時阻止冒泡，讓 <a> 正常導航
        quickMenu.querySelectorAll('.cy-quick-add-item').forEach(function (item) {
            item.addEventListener('click', function (e) {
                e.stopPropagation();
                // 不 preventDefault → <a> 正常跳轉
            });
        });
        // 觸發按鈕：toggle 選單顯示/隱藏
        quickTrigger.addEventListener('click', function (e) {
            e.preventDefault();
            e.stopPropagation();
            var isOpen = quickMenu.style.display !== 'none';
            quickMenu.style.display = isOpen ? 'none' : '';
            quickTrigger.style.background = isOpen ? '' : 'rgba(var(--wb-brand-rgb),0.15)';
            quickTrigger.style.borderColor = isOpen ? '' : 'var(--wb-brand)';
        });
        // 點擊其他地方關閉
        document.addEventListener('click', function (e) {
            if (!quickTrigger.contains(e.target)) {
                quickMenu.style.display = 'none';
                quickTrigger.style.background = '';
                quickTrigger.style.borderColor = '';
            }
        });
    }

    // === 底部導航點擊 → HUD logo pulse 動畫 ===
    var hudLogoBox = document.getElementById('hudLogoBox');
    if (hudLogoBox) {
        document.querySelectorAll('.cy-nav-item').forEach(function (navItem) {
            navItem.addEventListener('click', function () {
                hudLogoBox.classList.remove('pulse');
                // 強制 reflow 讓動畫可重複觸發
                void hudLogoBox.offsetWidth;
                hudLogoBox.classList.add('pulse');
            });
        });
    }

    // === FAB 相機 — 只在主頁顯示，照片頁隱藏（其餘頁面預設沒注入 FAB） ===
    var fabCamera = document.querySelector('.cy-fab-camera');
    if (fabCamera && window.location.pathname.match(/\/photos\b/)) {
        fabCamera.style.display = 'none';
    }

    // === FAB 相機 — 拍照後暫存 sessionStorage、跳到上傳頁讓使用者填表單 ===
    // File 物件無法跨頁傳遞，所以先讀成 base64 dataURL 暫存到 sessionStorage，
    // upload 頁載入時會讀回來、轉成 File 注入 batch 並自動產生縮圖、抓 EXIF GPS。
    // 使用者就能補填分類/階段/地點等表單後再送出。
    var fabInput = document.getElementById('fab_camera_input');
    var fabBtn = document.querySelector('.cy-fab-camera-btn');
    if (fabInput) {
        fabInput.addEventListener('change', function () {
            if (!fabInput.files || !fabInput.files[0]) return;
            var m = window.location.pathname.match(/\/(?:my\/)?construction\/(\d+)(?:\/|$)/);
            if (!m) return;
            var pid = parseInt(m[1], 10);
            var file = fabInput.files[0];

            if (fabBtn) { fabBtn.textContent = '⏳'; fabBtn.dataset.ic = 'clock'; fabBtn.style.pointerEvents = 'none'; }

            var fr = new FileReader();
            fr.onload = function () {
                try {
                    sessionStorage.setItem('cy_pending_photo', JSON.stringify({
                        dataUrl: fr.result,
                        filename: file.name || 'photo.jpg',
                        type: file.type || 'image/jpeg',
                        size: file.size,
                    }));
                } catch (e) {
                    if (fabBtn) { fabBtn.textContent = '📷'; fabBtn.dataset.ic = 'camera'; fabBtn.style.pointerEvents = ''; }
                    alert('照片暫存失敗（可能是檔案過大）：' + e);
                    return;
                }
                window.location.href = '/construction/' + pid + '/photo/upload?from=fab';
            };
            fr.onerror = function () {
                if (fabBtn) { fabBtn.textContent = '📷'; fabBtn.dataset.ic = 'camera'; fabBtn.style.pointerEvents = ''; }
                alert('讀取照片失敗');
            };
            fr.readAsDataURL(file);
        });
    }

    // === 事件卡片 dismiss ===
    document.querySelectorAll('[data-dismiss-event]').forEach(function (btn) {
        btn.addEventListener('click', function () {
            var card = btn.closest('.cy-event-card');
            if (card) {
                card.style.transition = 'opacity 0.3s, max-height 0.3s';
                card.style.opacity = '0';
                card.style.maxHeight = '0';
                card.style.overflow = 'hidden';
                card.style.marginBottom = '0';
                card.style.padding = '0';
                setTimeout(function () { card.remove(); }, 300);
            }
        });
    });

    // === 可摺疊區塊 ===
    document.querySelectorAll('[data-collapse-toggle]').forEach(function (trigger) {
        trigger.addEventListener('click', function () {
            var targetId = trigger.getAttribute('data-collapse-toggle');
            var target = document.getElementById(targetId);
            if (!target) return;
            var isHidden = target.style.display === 'none';
            target.style.display = isHidden ? '' : 'none';
            var icon = trigger.querySelector('.fa-chevron-down, .fa-chevron-up');
            if (icon) {
                icon.classList.toggle('fa-chevron-down');
                icon.classList.toggle('fa-chevron-up');
            }
        });
    });

    // === 安全衛生 yes/no 按鈕 toggle（Selection 型別）===
    document.querySelectorAll('.cy-yesno-group').forEach(function (group) {
        var hidden = group.querySelector('input[type="hidden"]');
        var btns = group.querySelectorAll('.cy-yesno-btn');

        // 初始化：依 hidden value 高亮對應按鈕
        var initVal = hidden ? hidden.value : '';
        if (initVal) {
            btns.forEach(function (b) {
                if (b.getAttribute('data-value') === initVal) {
                    b.classList.add('active');
                }
            });
        }

        btns.forEach(function (btn) {
            btn.addEventListener('click', function () {
                var val = btn.getAttribute('data-value');
                btns.forEach(function (b) { b.classList.remove('active'); });
                btn.classList.add('active');
                if (hidden) hidden.value = val;
            });
        });
    });

    // === 問題標記 checkbox → 條件顯示 issue_description ===
    document.querySelectorAll('.issue-checkbox').forEach(function (cb) {
        var wrap = cb.closest('.cy-card-body') || cb.parentElement.parentElement;
        var descWrap = wrap.querySelector('.issue-desc-wrap');
        if (!descWrap) return;

        cb.addEventListener('change', function () {
            descWrap.style.display = cb.checked ? '' : 'none';
        });
    });

    // === 工項下拉 / 自行輸入切換 ===
    // 初始化時備份原始 select HTML（避免切換後找不到原始下拉）
    var _origSelectHTML = '';
    var _origSelect = document.querySelector('.work-line-item[data-index="0"] select.work-item-select');
    if (_origSelect) {
        _origSelectHTML = _origSelect.outerHTML;
    }

    // 切換某一列的模式：'contract'(契約工項下拉) ↔ 'extra'(自填純文字)
    // extra 模式：欄位改名 line_custom_name_{idx}，並把 line_entry_type 設為 'extra'
    function setLineMode(card, mode) {
        var idx = card.getAttribute('data-index');
        var field = card.querySelector('.work-item-select');
        var hidden = card.querySelector('.line-entry-type');
        var toggleBtn = card.querySelector('.toggle-input-mode');
        if (!field) return;

        if (mode === 'extra' && field.tagName === 'SELECT') {
            var input = document.createElement('input');
            input.type = 'text';
            input.name = 'line_custom_name_' + idx;
            input.className = 'form-control work-item-select';
            input.placeholder = '輸入自填項目（如：工區復舊）';
            field.parentElement.replaceChild(input, field);
            if (hidden) hidden.value = 'extra';
            if (toggleBtn) toggleBtn.textContent = '切換下拉選擇';
        } else if (mode === 'contract' && field.tagName !== 'SELECT' && _origSelectHTML) {
            var temp = document.createElement('div');
            temp.innerHTML = _origSelectHTML;
            var newSel = temp.firstChild;
            newSel.name = 'line_work_item_id_' + idx;
            newSel.selectedIndex = 0;
            field.parentElement.replaceChild(newSel, field);
            if (hidden) hidden.value = 'contract';
            if (toggleBtn) toggleBtn.textContent = '切換自行輸入';
            // V3 合併：還原成下拉後，重新綁定「選工項自動帶入單位」(同事 V2 功能)
            bindWorkItemUnitSync(card);
        }
    }

    // 選定工項 → 自動帶入單位（讀 option 的 data-unit）— 同事 V2 功能
    function bindWorkItemUnitSync(card) {
        var sel = card.querySelector('select.work-item-select');
        if (!sel) return;
        var unitInput = card.querySelector('.line-unit-input');
        if (!unitInput) return;
        sel.addEventListener('change', function () {
            var opt = sel.options[sel.selectedIndex];
            var unit = opt ? (opt.getAttribute('data-unit') || '') : '';
            unitInput.value = unit;
        });
    }

    function bindToggle(card) {
        var toggleBtn = card.querySelector('.toggle-input-mode');
        if (!toggleBtn) return;
        toggleBtn.addEventListener('click', function () {
            var field = card.querySelector('.work-item-select');
            if (!field) return;
            setLineMode(card, field.tagName === 'SELECT' ? 'extra' : 'contract');
        });
    }

    // V3 合併：每列同時綁定「自填切換(你 V1)」與「單位自動帶入(同事 V2)」
    document.querySelectorAll('.work-line-item').forEach(function (card) {
        bindToggle(card);
        bindWorkItemUnitSync(card);
    });

    // === 新增/刪除工項行 ===
    var lineContainer = document.getElementById('work_lines_container');
    var addLineBtn = document.getElementById('btn_add_line');
    var lineCount = 1; // 已有第 0 行

    if (addLineBtn && lineContainer) {
        addLineBtn.addEventListener('click', function () {
            var idx = lineCount;
            lineCount++;

            // 複製第一行的結構
            var firstLine = lineContainer.querySelector('.work-line-item');
            if (!firstLine) return;
            var newLine = firstLine.cloneNode(true);

            // 更新 index 與標題
            newLine.setAttribute('data-index', idx);
            var titleSpan = newLine.querySelector('span');
            if (titleSpan) titleSpan.textContent = '項目 ' + (idx + 1);

            // 若來源列當下是「自填輸入」狀態，clone 會帶 input；先還原成契約工項下拉
            var field = newLine.querySelector('.work-item-select');
            if (field && field.tagName !== 'SELECT' && _origSelectHTML) {
                var temp = document.createElement('div');
                temp.innerHTML = _origSelectHTML;
                field.parentElement.replaceChild(temp.firstChild, field);
            }

            // 更新 name/id 並清空值
            var inputs = newLine.querySelectorAll('input, select, textarea');
            inputs.forEach(function (inp) {
                if (inp.name) inp.name = inp.name.replace(/_\d+$/, '_' + idx);
                if (inp.id) inp.id = inp.id.replace(/_\d+$/, '_' + idx);
                if (inp.tagName === 'SELECT') {
                    inp.selectedIndex = 0;
                } else if (inp.type === 'checkbox') {
                    inp.checked = false;
                } else if (inp.classList.contains('line-entry-type')) {
                    inp.value = 'contract';   // 預設為契約工項
                } else {
                    inp.value = '';
                }
            });
            // 確保工項下拉 name 正確、切換鈕文字復位
            var sel2 = newLine.querySelector('select.work-item-select');
            if (sel2) sel2.name = 'line_work_item_id_' + idx;
            var toggleBtn2 = newLine.querySelector('.toggle-input-mode');
            if (toggleBtn2) toggleBtn2.textContent = '切換自行輸入';

            // 隱藏問題說明
            var issueWrap = newLine.querySelector('.issue-desc-wrap');
            if (issueWrap) issueWrap.style.display = 'none';

            // 重新綁定事件
            var issueCb = newLine.querySelector('.issue-checkbox');
            if (issueCb && issueWrap) {
                issueCb.addEventListener('change', function () {
                    issueWrap.style.display = issueCb.checked ? '' : 'none';
                });
            }
            bindToggle(newLine);

            // 綁定新行的工項 select → 單位同步
            bindWorkItemUnitSync(newLine);

            lineContainer.appendChild(newLine);
        });

        // 刪除工項行（事件委派）
        lineContainer.addEventListener('click', function (e) {
            var btn = e.target.closest('.btn-remove-line');
            if (!btn) return;
            var items = lineContainer.querySelectorAll('.work-line-item');
            if (items.length <= 1) return; // 至少保留一行
            var card = btn.closest('.work-line-item');
            if (card) card.remove();
        });
    }

    // === 自主檢查：三按鈕 toggle (pass/defect/na) + 計數更新 ===
    function updateInspCounts() {
        // 詳情頁沒有按鈕，計數由模板依 check_result 算好；這裡不能覆蓋成 0
        if (!document.querySelector('.insp-check-btn')) return;
        var passCount = document.querySelectorAll('.insp-check-btn.active[data-result="pass"]').length;
        var defectCount = document.querySelectorAll('.insp-check-btn.active[data-result="defect"]').length;
        var naCount = document.querySelectorAll('.insp-check-btn.active[data-result="na"]').length;
        var passEl = document.querySelector('.insp-count-pass');
        var defectEl = document.querySelector('.insp-count-defect');
        var naEl = document.querySelector('.insp-count-na');
        if (passEl) passEl.textContent = passCount;
        if (defectEl) defectEl.textContent = defectCount;
        if (naEl) naEl.textContent = naCount;
    }

    document.querySelectorAll('.insp-check-group').forEach(function (group) {
        var hidden = group.querySelector('input[type="hidden"]');
        var btns = group.querySelectorAll('.insp-check-btn');

        btns.forEach(function (btn) {
            btn.addEventListener('click', function () {
                btns.forEach(function (b) { b.classList.remove('active'); });
                btn.classList.add('active');
                if (hidden) hidden.value = btn.getAttribute('data-result');
                updateInspCounts();
            });
        });
    });

    // 頁面載入時計算初始計數
    updateInspCounts();

    // === 批次照片上傳 ===
    var batchCameraInput = document.getElementById('photo_camera_input');
    var batchGalleryInput = document.getElementById('photo_gallery_input');
    var btnCamera = document.getElementById('btn_camera');
    var btnGallery = document.getElementById('btn_gallery');
    var btnBatchUpload = document.getElementById('btn_batch_upload');

    if (btnCamera && batchCameraInput) {
        var batchFiles = [];
        var batchIdCounter = 0;
        var BATCH_MAX = 50;
        var isUploading = false;

        // === 處理 FAB 帶過來的暫存照片（cy_pending_photo）===
        // 如果使用者是從首頁 FAB 拍照進來，照片已經暫存在 sessionStorage，
        // 這裡讀回來、轉 File、丟進 batch，並讓使用者繼續填分類/階段/GPS 表單。
        try {
            var pendingRaw = sessionStorage.getItem('cy_pending_photo');
            if (pendingRaw) {
                var pending = JSON.parse(pendingRaw);
                sessionStorage.removeItem('cy_pending_photo');
                if (pending && pending.dataUrl) {
                    // dataURL → Blob → File
                    var parts = pending.dataUrl.split(',');
                    var byteString = atob(parts[1] || '');
                    var ab = new ArrayBuffer(byteString.length);
                    var ia = new Uint8Array(ab);
                    for (var i = 0; i < byteString.length; i++) ia[i] = byteString.charCodeAt(i);
                    var pendingFile = new File([ab], pending.filename || 'photo.jpg', {
                        type: pending.type || 'image/jpeg',
                    });
                    // 等 addFilesToBatch 定義後再呼叫（function 已 hoist，可直接呼叫）
                    addFilesToBatch([pendingFile], true);
                }
            }
        } catch (e) { /* 無效就略過 */ }

        // 觸發拍照
        btnCamera.addEventListener('click', function () {
            batchCameraInput.click();
        });

        // 觸發相簿選擇
        btnGallery.addEventListener('click', function () {
            batchGalleryInput.click();
        });

        // 拍照回傳（單張）
        batchCameraInput.addEventListener('change', function () {
            if (batchCameraInput.files.length > 0) {
                addFilesToBatch([batchCameraInput.files[0]], true);
                batchCameraInput.value = '';
            }
        });

        // 相簿回傳（多張）
        batchGalleryInput.addEventListener('change', function () {
            if (batchGalleryInput.files.length > 0) {
                var files = Array.prototype.slice.call(batchGalleryInput.files);
                addFilesToBatch(files);
                batchGalleryInput.value = '';
            }
        });

        // 將檔案加入批次
        function addFilesToBatch(files, fromCamera) {
            var remaining = BATCH_MAX - batchFiles.length;
            if (remaining <= 0) {
                alert('一次最多上傳 ' + BATCH_MAX + ' 張照片');
                return;
            }
            var toAdd = files.slice(0, remaining);
            if (toAdd.length < files.length) {
                alert('已達上限，僅加入前 ' + toAdd.length + ' 張（上限 ' + BATCH_MAX + ' 張）');
            }
            toAdd.forEach(function (file) {
                if (!file.type.startsWith('image/')) return;
                var id = ++batchIdCounter;
                var item = { file: file, id: id, thumbnail: '' };
                batchFiles.push(item);
                // 產生縮圖
                generateThumbnail(file, function (dataUrl) {
                    item.thumbnail = dataUrl;
                    renderBatchGrid();
                });
                locateItem(item, fromCamera);
            });
            renderBatchGrid();
            renderGeoStatus();
        }

        // 每張照片各自找位置，不共用：
        //   1. 照片檔本身有 EXIF GPS → 不送座標，由伺服器讀（來源才會記成「照片 EXIF」）
        //   2. 現場剛拍、但手機把 EXIF 位置拿掉了 → 改用手機當下的位置
        //   3. 從相簿選的照片不代抓（人不一定還在拍照的地方），在畫面上提醒
        // 緯度／經度欄是使用者自己填的，有填就套用到整批、蓋過上面三種。
        function locateItem(item, fromCamera) {
            item.geo = 'pending';
            item.located = readExifGps(item.file).then(function (gps) {
                if (gps) { item.geo = 'exif'; return; }
                if (!fromCamera) { item.geo = 'none'; return; }
                return currentPosition().then(function (pos) {
                    item.geo = pos ? 'device' : 'none';
                    item.position = pos;
                });
            }).catch(function () { item.geo = 'none'; }).then(renderGeoStatus);
        }

        // 手機當下的位置；不支援、非 HTTPS、拒絕或逾時都回 null，不擋上傳
        function currentPosition() {
            return new Promise(function (resolve) {
                if (!navigator.geolocation || !window.isSecureContext) { resolve(null); return; }
                navigator.geolocation.getCurrentPosition(
                    function (pos) { resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude }); },
                    function () { resolve(null); },
                    { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 }
                );
            });
        }

        // 上傳前就講清楚幾張沒有位置，不要等傳完才發現
        function renderGeoStatus() {
            var statusEl = document.getElementById('gps_status');
            var latInput = document.getElementById('photo_latitude');
            var lngInput = document.getElementById('photo_longitude');
            if (!statusEl || (latInput && lngInput && latInput.value && lngInput.value)) return;
            var count = function (geo) {
                return batchFiles.filter(function (item) { return item.geo === geo; }).length;
            };
            var missing = count('none');
            if (!batchFiles.length) {
                statusEl.textContent = '未定位也可直接上傳';
                statusEl.style.color = 'var(--wb-t3)';
            } else if (count('pending')) {
                statusEl.textContent = '讀取照片位置中...';
                statusEl.style.color = 'var(--wb-t3)';
            } else if (!missing) {
                statusEl.textContent = '✓ ' + batchFiles.length + ' 張照片都有位置';
                statusEl.style.color = 'var(--wb-green)';
            } else {
                statusEl.textContent = missing + ' 張照片沒有位置資料。人在現場可按「抓取目前位置」；' +
                    (statusEl.getAttribute('data-project-located') === '1'
                        ? '留空會用工程的座標'
                        : '這個工程也沒有設座標，留空就不會出現在地圖上');
                statusEl.style.color = 'var(--wb-amber)';
            }
        }

        // 純 vanilla JS 解析 JPEG EXIF 的 GPS 座標
        // 回傳 Promise<{lat, lng} | null>，任何失敗都 resolve(null)
        function readExifGps(file) {
            return new Promise(function (resolve) {
                if (!file || !/jpe?g$/i.test(file.type)) {
                    resolve(null);
                    return;
                }
                // 只讀前 256KB，EXIF 在開頭
                var blob = file.slice(0, 256 * 1024);
                var reader = new FileReader();
                reader.onerror = function () { resolve(null); };
                reader.onload = function (e) {
                    try {
                        var view = new DataView(e.target.result);
                        // JPEG SOI
                        if (view.getUint16(0, false) !== 0xFFD8) { resolve(null); return; }
                        var length = view.byteLength;
                        var offset = 2;
                        var tiffOffset = -1;
                        while (offset < length) {
                            if (view.getUint8(offset) !== 0xFF) { resolve(null); return; }
                            var marker = view.getUint8(offset + 1);
                            // APP1 也可能是 XMP（修圖軟體會放在 Exif 前面），不是 "Exif" 就跳過繼續找
                            if (marker === 0xE1 && view.getUint32(offset + 4, false) === 0x45786966) {
                                tiffOffset = offset + 10;
                                break;
                            }
                            offset += 2 + view.getUint16(offset + 2, false);
                        }
                        if (tiffOffset < 0) { resolve(null); return; }
                        // TIFF header: byte order
                        var bom = view.getUint16(tiffOffset, false);
                        var little;
                        if (bom === 0x4949) little = true;
                        else if (bom === 0x4D4D) little = false;
                        else { resolve(null); return; }
                        if (view.getUint16(tiffOffset + 2, little) !== 0x002A) { resolve(null); return; }
                        var ifd0Offset = tiffOffset + view.getUint32(tiffOffset + 4, little);
                        // 掃 IFD0，找 GPS IFD (tag 0x8825)
                        var gpsIfdOffset = findTag(view, ifd0Offset, little, 0x8825);
                        if (!gpsIfdOffset) { resolve(null); return; }
                        gpsIfdOffset = tiffOffset + gpsIfdOffset;
                        // 抓 GPS IFD 裡的 lat/lng 與 ref
                        var gps = parseGpsIfd(view, gpsIfdOffset, tiffOffset, little);
                        resolve(gps);
                    } catch (err) {
                        resolve(null);
                    }
                };
                reader.readAsArrayBuffer(blob);
            });
        }

        // 在指定 IFD 中尋找 tag 的 value（只支援 LONG 型）
        function findTag(view, ifdOffset, little, targetTag) {
            var entries = view.getUint16(ifdOffset, little);
            for (var i = 0; i < entries; i++) {
                var entry = ifdOffset + 2 + i * 12;
                var tag = view.getUint16(entry, little);
                if (tag === targetTag) {
                    return view.getUint32(entry + 8, little);
                }
            }
            return 0;
        }

        // 解析 GPS IFD，回傳 {lat, lng} 或 null
        function parseGpsIfd(view, ifdOffset, tiffOffset, little) {
            var entries = view.getUint16(ifdOffset, little);
            var latRef = null, lngRef = null, lat = null, lng = null;
            for (var i = 0; i < entries; i++) {
                var entry = ifdOffset + 2 + i * 12;
                var tag = view.getUint16(entry, little);
                var type = view.getUint16(entry + 2, little);
                var count = view.getUint32(entry + 4, little);
                var valueOffset = entry + 8;
                if (tag === 0x0001 && type === 2) {
                    latRef = String.fromCharCode(view.getUint8(valueOffset));
                } else if (tag === 0x0003 && type === 2) {
                    lngRef = String.fromCharCode(view.getUint8(valueOffset));
                } else if (tag === 0x0002 && type === 5 && count === 3) {
                    lat = readRational3(view, tiffOffset + view.getUint32(valueOffset, little), little);
                } else if (tag === 0x0004 && type === 5 && count === 3) {
                    lng = readRational3(view, tiffOffset + view.getUint32(valueOffset, little), little);
                }
            }
            if (lat === null || lng === null || !latRef || !lngRef) return null;
            var latDec = dmsToDec(lat);
            var lngDec = dmsToDec(lng);
            if (latRef === 'S') latDec = -latDec;
            if (lngRef === 'W') lngDec = -lngDec;
            if (isNaN(latDec) || isNaN(lngDec)) return null;
            return { lat: latDec, lng: lngDec };
        }

        // 讀取 3 個 RATIONAL (度/分/秒)
        function readRational3(view, offset, little) {
            var out = [];
            for (var i = 0; i < 3; i++) {
                var num = view.getUint32(offset + i * 8, little);
                var den = view.getUint32(offset + i * 8 + 4, little);
                out.push(den === 0 ? 0 : num / den);
            }
            return out;
        }

        // 度分秒 → 十進制
        function dmsToDec(dms) {
            return dms[0] + dms[1] / 60 + dms[2] / 3600;
        }

        // canvas 縮圖產生（避免載入原圖到 DOM）
        function generateThumbnail(file, callback) {
            var reader = new FileReader();
            reader.onload = function (e) {
                var img = new Image();
                img.onload = function () {
                    var canvas = document.createElement('canvas');
                    var maxW = 200;
                    var scale = Math.min(maxW / img.width, maxW / img.height);
                    if (scale > 1) scale = 1;
                    canvas.width = img.width * scale;
                    canvas.height = img.height * scale;
                    canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
                    callback(canvas.toDataURL('image/jpeg', 0.7));
                };
                img.src = e.target.result;
            };
            reader.readAsDataURL(file);
        }

        // 渲染縮圖網格
        function renderBatchGrid() {
            var grid = document.getElementById('photo_batch_grid');
            var empty = document.getElementById('photo_batch_empty');
            var countEl = document.getElementById('photo_batch_count');
            var countNum = document.getElementById('batch_count_num');
            var btnCount = document.getElementById('upload_btn_count');

            if (!grid) return;
            grid.innerHTML = '';

            if (batchFiles.length === 0) {
                if (empty) empty.style.display = '';
                if (countEl) countEl.style.display = 'none';
                if (btnBatchUpload) btnBatchUpload.disabled = true;
            } else {
                if (empty) empty.style.display = 'none';
                if (countEl) countEl.style.display = '';
                if (countNum) countNum.textContent = batchFiles.length;
                if (btnCount) btnCount.textContent = batchFiles.length;
                if (btnBatchUpload) btnBatchUpload.disabled = false;
            }

            batchFiles.forEach(function (item) {
                var div = document.createElement('div');
                div.className = 'batch-photo-item';

                var imgEl = document.createElement('img');
                imgEl.alt = item.file.name;
                imgEl.src = item.thumbnail || 'data:image/gif;base64,R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==';
                div.appendChild(imgEl);

                // 移除按鈕
                var removeBtn = document.createElement('button');
                removeBtn.className = 'batch-photo-remove';
                removeBtn.type = 'button';
                removeBtn.innerHTML = '&times;';
                removeBtn.setAttribute('data-id', item.id);
                removeBtn.addEventListener('click', function () {
                    removeBatchFile(item.id);
                });
                div.appendChild(removeBtn);

                // 檔名
                var nameDiv = document.createElement('div');
                nameDiv.className = 'batch-photo-name';
                nameDiv.textContent = item.file.name;
                div.appendChild(nameDiv);

                // 大檔警告
                if (item.file.size > 10 * 1024 * 1024) {
                    var warnDiv = document.createElement('div');
                    warnDiv.style.cssText = 'font-size: 0.7rem; color: var(--wb-amber); padding: 0 4px 2px;';
                    warnDiv.textContent = '⚠ ' + (item.file.size / 1024 / 1024).toFixed(1) + 'MB';
                    div.appendChild(warnDiv);
                }

                grid.appendChild(div);
            });
        }

        // 移除單張照片
        function removeBatchFile(id) {
            batchFiles = batchFiles.filter(function (item) { return item.id !== id; });
            renderBatchGrid();
            renderGeoStatus();
        }

        // 檔案轉 base64
        function fileToBase64(file) {
            return new Promise(function (resolve, reject) {
                var reader = new FileReader();
                reader.onload = function () {
                    // 去掉 data:image/...;base64, 前綴
                    var result = reader.result;
                    var idx = result.indexOf(',');
                    resolve(idx >= 0 ? result.substring(idx + 1) : result);
                };
                reader.onerror = reject;
                reader.readAsDataURL(file);
            });
        }

        // 批次上傳按鈕
        if (btnBatchUpload) {
            btnBatchUpload.addEventListener('click', function () {
                if (isUploading || batchFiles.length === 0) return;
                startBatchUpload();
            });
        }

        // 開始批次上傳
        function startBatchUpload() {
            isUploading = true;
            btnBatchUpload.disabled = true;
            btnCamera.disabled = true;
            btnGallery.disabled = true;

            // 收集共用 metadata
            var form = document.getElementById('batch_upload_form');
            var metadata = {
                project_id: parseInt(form.querySelector('input[name="project_id"]').value),
                description: (form.querySelector('textarea[name="description"]').value || '').trim(),
                category: form.querySelector('select[name="category"]').value || '',
                construction_phase: form.querySelector('select[name="construction_phase"]').value || '',
                source_model: form.querySelector('select[name="source_model"]').value || '',
                location_description: (form.querySelector('input[name="location_description"]').value || '').trim(),
                latitude: form.querySelector('input[name="latitude"]').value || '',
                longitude: form.querySelector('input[name="longitude"]').value || '',
                photo_date: form.querySelector('input[name="photo_date"]').value || ''
            };

            var overlay = document.getElementById('upload_progress_overlay');
            var progressBar = document.getElementById('upload_progress_bar');
            var progressText = document.getElementById('upload_progress_text');
            var progressFile = document.getElementById('upload_progress_file');

            if (overlay) overlay.style.display = '';

            var total = batchFiles.length;
            var successCount = 0;
            var failedFiles = [];

            // 防止離開頁面
            window.addEventListener('beforeunload', preventUnload);

            // 逐張上傳
            var chain = Promise.resolve();
            batchFiles.slice().forEach(function (item, index) {
                chain = chain.then(function () {
                    // 更新進度
                    var pct = Math.round(((index) / total) * 100);
                    if (progressBar) progressBar.style.width = pct + '%';
                    if (progressText) progressText.textContent = (index + 1) + ' / ' + total;
                    if (progressFile) progressFile.textContent = item.file.name;

                    // 位置還在抓就等它（最多 10 秒，抓不到照樣上傳）
                    return Promise.resolve(item.located).then(function () {
                        return fileToBase64(item.file);
                    }).then(function (b64) {
                        var params = {};
                        // 合併 metadata
                        for (var k in metadata) {
                            if (metadata.hasOwnProperty(k)) params[k] = metadata[k];
                        }
                        if (!(params.latitude && params.longitude) && item.position) {
                            params.latitude = item.position.lat.toFixed(6);
                            params.longitude = item.position.lng.toFixed(6);
                        }
                        params.photo_data = b64;
                        params.filename = item.file.name;

                        return fetch('/construction/photo/upload/ajax', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({
                                jsonrpc: '2.0',
                                method: 'call',
                                params: params
                            })
                        });
                    }).then(function (res) { return res.json(); })
                      .then(function (data) {
                          if (data.result && data.result.success) {
                              successCount++;
                          } else {
                              failedFiles.push(item.file.name);
                          }
                      })
                      .catch(function () {
                          failedFiles.push(item.file.name);
                      });
                });
            });

            chain.then(function () {
                // 上傳完成
                if (progressBar) progressBar.style.width = '100%';
                window.removeEventListener('beforeunload', preventUnload);
                isUploading = false;

                if (failedFiles.length === 0) {
                    // 全部成功 → 跳轉
                    window.location.href = '/construction/' + metadata.project_id + '/photos/grid?message=uploaded&count=' + successCount;
                } else {
                    // 部分失敗
                    if (overlay) overlay.style.display = 'none';
                    // 移除成功的，保留失敗的
                    batchFiles = batchFiles.filter(function (item) {
                        return failedFiles.indexOf(item.file.name) >= 0;
                    });
                    renderBatchGrid();
                    btnBatchUpload.disabled = false;
                    btnCamera.disabled = false;
                    btnGallery.disabled = false;
                    alert('上傳完成：' + successCount + ' 張成功，' + failedFiles.length + ' 張失敗\n失敗檔案：' + failedFiles.join(', '));
                }
            });
        }

        function preventUnload(e) {
            e.preventDefault();
            e.returnValue = '';
        }
    }

    // === 通用 GPS 定位(供 photos block 等使用)===
    // 用法: <button onclick="cyGetGeo(this);"> — 會找最近 form 內的 .cy-photos-lat / .cy-photos-lng
    window.cyGetGeo = function (btn) {
        var form = btn.closest('form');
        if (!form) return;
        var latInput = form.querySelector('.cy-photos-lat');
        var lngInput = form.querySelector('.cy-photos-lng');
        if (!navigator.geolocation) {
            btn.textContent = '不支援 GPS';
            return;
        }
        var origText = btn.innerHTML;
        btn.innerHTML = '<i class="fa fa-spinner fa-spin"/> 定位中...';
        navigator.geolocation.getCurrentPosition(
            function (pos) {
                if (latInput) latInput.value = pos.coords.latitude.toFixed(6);
                if (lngInput) lngInput.value = pos.coords.longitude.toFixed(6);
                btn.innerHTML = '<i class="fa fa-check"/> 已取得';
            },
            function () {
                btn.innerHTML = origText;
                alert('無法取得位置');
            },
            { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
        );
    };

    // === GPS 定位 ===
    var gpsBtn = document.getElementById('btn_get_gps');
    if (gpsBtn) {
        gpsBtn.addEventListener('click', function () {
            var latInput = document.getElementById('photo_latitude');
            var lngInput = document.getElementById('photo_longitude');
            var statusEl = document.getElementById('gps_status');

            if (!navigator.geolocation) {
                if (statusEl) statusEl.textContent = '瀏覽器不支援 GPS';
                return;
            }

            // HTTP 環境瀏覽器會擋 geolocation，先預檢避免使用者卡在「定位中...」
            var isSecure = window.isSecureContext || location.hostname === 'localhost' || location.hostname === '127.0.0.1';
            if (!isSecure) {
                if (statusEl) {
                    statusEl.textContent = '此網址非 HTTPS，無法取得 GPS — 請改用相機拍攝（自動帶 EXIF 座標）或手動輸入';
                    statusEl.style.color = 'var(--wb-red)';
                }
                return;
            }

            if (statusEl) statusEl.textContent = '定位中...';

            navigator.geolocation.getCurrentPosition(
                function (pos) {
                    if (latInput) latInput.value = pos.coords.latitude.toFixed(6);
                    if (lngInput) lngInput.value = pos.coords.longitude.toFixed(6);
                    if (statusEl) statusEl.textContent = '✓ 已取得';
                    if (statusEl) statusEl.style.color = 'var(--wb-green)';
                },
                function (err) {
                    var msg = '定位失敗';
                    if (err.code === 1) msg = '使用者拒絕定位';
                    else if (err.code === 2) msg = '無法取得位置';
                    else if (err.code === 3) msg = '定位逾時';
                    if (statusEl) statusEl.textContent = msg;
                    if (statusEl) statusEl.style.color = 'var(--wb-red)';
                },
                { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
            );
        });
    }

    // === 缺失類型按鈕 toggle ===
    var defectTypeBtns = document.getElementById('defect_type_btns');
    var defectTypeHidden = document.getElementById('defect_type_hidden');
    // 缺失類別 → 檢查類型 反推對應（須與後端 defect_constants.py 一致）
    var CATEGORY_TO_CHECK_TYPE = {
        material: '施工檢查', workmanship: '施工檢查', dimension: '施工檢查',
        document: '施工檢查', other: '施工檢查',
        safety: '安衛及環境清潔檢查', environment: '安衛及環境清潔檢查'
    };
    var checkTypeDisplay = document.getElementById('check_type_display');
    if (defectTypeBtns && defectTypeHidden) {
        defectTypeBtns.querySelectorAll('.cy-type-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                defectTypeBtns.querySelectorAll('.cy-type-btn').forEach(function (b) {
                    b.style.background = 'var(--wb-bg3)';
                    b.style.color = 'var(--wb-t2)';
                });
                btn.style.background = 'var(--wb-amber)';
                btn.style.color = 'var(--wb-on-brand)';
                var val = btn.getAttribute('data-value');
                defectTypeHidden.value = val;
                // 即時反推並顯示對應檢查類型
                if (checkTypeDisplay) {
                    checkTypeDisplay.textContent = CATEGORY_TO_CHECK_TYPE[val] || '施工檢查';
                }
            });
        });
    }

    // === 缺失照片預覽 ===
    var defectPhotoInput = document.getElementById('defect_photo_input');
    var defectPhotoPreview = document.getElementById('defect_photo_preview');
    var defectPhotoImg = document.getElementById('defect_photo_preview_img');
    if (defectPhotoInput && defectPhotoPreview && defectPhotoImg) {
        defectPhotoInput.addEventListener('change', function () {
            var file = defectPhotoInput.files[0];
            if (file && file.type.startsWith('image/')) {
                var reader = new FileReader();
                reader.onload = function (e) {
                    defectPhotoImg.src = e.target.result;
                    defectPhotoPreview.style.display = '';
                };
                reader.readAsDataURL(file);
            } else {
                defectPhotoPreview.style.display = 'none';
            }
        });
    }

    // === 自主檢查表單：檢查時機（逐檢查類型各一組，可複選）===
    // 選項不寫死：紙本各家用字不同（「施工完成檢查」／「施工後檢查」），
    // 由後端 data-timing-map 帶進來，選定檢查類型後才知道要顯示哪一組。
    var timingBox = document.getElementById('inspection_timing_box');
    var timingMap = {};
    if (timingBox) {
        try {
            timingMap = JSON.parse(timingBox.dataset.timingMap || '{}');
        } catch (err) {
            timingMap = {};
        }
    }

    function renderTimingOptions(typeId) {
        if (!timingBox) return;
        var list = timingMap[String(typeId)] || [];
        if (!typeId) {
            timingBox.innerHTML = '<span style="font-size: 0.8rem; color: var(--wb-t3);">請先選擇檢查類型</span>';
            return;
        }
        if (!list.length) {
            timingBox.innerHTML = '<span style="font-size: 0.8rem; color: var(--wb-t3);">此檢查類型未設定檢查時機</span>';
            return;
        }
        var html = '';
        list.forEach(function (tm) {
            var cid = 'timing_opt_' + tm.id;
            // 行動優先：整個 label 都是可點區域，字與方框都放大到手指點得到
            html += '<label for="' + cid + '" style="display: inline-flex; align-items: center;'
                  + ' gap: 8px; font-size: 0.95rem; margin: 0; padding: 8px 12px;'
                  + ' min-height: 42px; border: 1px solid var(--wb-line);'
                  + ' border-radius: 8px; cursor: pointer;">';
            html += '<input type="checkbox" id="' + cid + '" name="inspection_timing_ids"'
                  + ' value="' + tm.id + '" style="width: 20px; height: 20px; margin: 0;'
                  + ' flex-shrink: 0;"/>';
            html += '<span>' + escHtml(tm.name) + '</span>';
            html += '</label>';
        });
        timingBox.innerHTML = html;
    }

    var timingTypeSelect = document.getElementById('inspection_type_select')
        || document.getElementById('inspection_type_select_reservation');
    if (timingBox && timingTypeSelect) {
        timingTypeSelect.addEventListener('change', function () {
            renderTimingOptions(timingTypeSelect.value);
            renderMeasureBlocks(timingTypeSelect.value);
        });
        renderTimingOptions(timingTypeSelect.value);
        renderMeasureBlocks(timingTypeSelect.value);
    }

    // === 自主檢查表單：量測區塊（表尾「丈量___位置…□合格□不合格」）===
    // 句型由後端切成文字段（N 個空格 → N+1 段），這裡在段與段之間插輸入框。
    // 只有設定過量測區塊的檢查類型才會出現這一區。
    var measureBox = document.getElementById('measure_blocks');
    var measureMap = {};
    if (measureBox) {
        try {
            measureMap = JSON.parse(measureBox.dataset.measureMap || '{}');
        } catch (err) {
            measureMap = {};
        }
    }
    var measureRowSeq = 0;

    function measureRowHtml(block, rowIdx) {
        var segs = block.segments || [];
        var html = '<div class="cy-card measure-row" style="margin-bottom: 8px;" data-idx="' + rowIdx + '">';
        html += '<div class="cy-card-body" style="padding: 10px 12px;">';
        html += '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;">';
        html += '<span style="font-size:0.78rem;color:var(--wb-t3);">第 ' + (rowIdx + 1) + ' 列</span>';
        html += '<button type="button" class="measure-del" data-idx="' + rowIdx + '"'
              + ' style="background:none;border:none;color:var(--wb-t3);font-size:0.8rem;">移除</button>';
        html += '</div>';
        html += '<input type="hidden" name="measure_block_' + rowIdx + '" value="' + block.id + '"/>';
        html += '<div style="font-size:0.85rem;line-height:2.2;">';
        segs.forEach(function (seg, j) {
            html += escHtml(seg);
            if (j < segs.length - 1) {
                html += '<input type="text" name="measure_value_' + rowIdx + '_' + j + '"'
                      + ' class="form-control measure-val"'
                      + ' style="display:inline-block;width:66px;height:28px;'
                      + 'font-size:0.85rem;padding:0 6px;margin:0 3px;"/>';
            }
        });
        html += '</div>';
        html += '<div class="insp-check-group" style="margin-top:8px;">';
        html += '<button type="button" class="insp-check-btn measure-res" data-idx="' + rowIdx + '" data-result="pass">合格</button>';
        html += '<button type="button" class="insp-check-btn measure-res" data-idx="' + rowIdx + '" data-result="fail">不合格</button>';
        html += '</div>';
        html += '<input type="hidden" name="measure_result_' + rowIdx + '" value="" class="measure-res-hidden" data-idx="' + rowIdx + '"/>';
        html += '</div></div>';
        return html;
    }

    function renderMeasureBlocks(typeId) {
        if (!measureBox) return;
        measureBox.innerHTML = '';
        measureRowSeq = 0;
        var blocks = measureMap[String(typeId)] || [];
        if (!typeId || !blocks.length) return;
        blocks.forEach(function (block) {
            var wrap = document.createElement('div');
            wrap.style.marginBottom = '14px';
            var rows = '';
            // 紙本預印幾列就先給幾列空白（空列送出時會被略過，不會建成記錄）
            var initial = Math.max(1, parseInt(block.row_count, 10) || 1);
            for (var k = 0; k < initial; k++) {
                rows += measureRowHtml(block, measureRowSeq);
                measureRowSeq++;
            }
            wrap.innerHTML =
                '<div class="cy-section-title">' + escHtml(block.name) + '</div>' +
                '<div style="font-size:0.75rem;color:var(--wb-t3);margin-bottom:6px;">'
                + '沒有量測的列留白即可，不會被建成記錄。</div>'
                + '<div class="measure-rows">' + rows + '</div>'
                + '<button type="button" class="measure-add" data-block="' + block.id + '"'
                + ' style="margin-top:4px;background:none;border:1px dashed var(--wb-line);'
                + 'border-radius:6px;padding:6px 12px;font-size:0.8rem;color:var(--wb-t2);">'
                + '+ 新增一列</button>';
            measureBox.appendChild(wrap);
        });
    }

    if (measureBox) {
        measureBox.addEventListener('click', function (ev) {
            var addBtn = ev.target.closest('.measure-add');
            if (addBtn) {
                var bid = addBtn.dataset.block;
                var block = null;
                Object.keys(measureMap).forEach(function (k) {
                    measureMap[k].forEach(function (b) {
                        if (String(b.id) === String(bid)) block = b;
                    });
                });
                if (block) {
                    var holder = addBtn.parentNode.querySelector('.measure-rows');
                    holder.insertAdjacentHTML('beforeend',
                        measureRowHtml(block, measureRowSeq));
                    measureRowSeq++;
                }
                return;
            }
            var delBtn = ev.target.closest('.measure-del');
            if (delBtn) {
                // 只清空不移除節點：欄位名是連號的，抽掉一列會讓後端的
                // while 迴圈提早停在缺口上，後面的列整批讀不到。
                var row = delBtn.closest('.measure-row');
                row.querySelectorAll('input.measure-val').forEach(function (inp) {
                    inp.value = '';
                });
                var hid = row.querySelector('.measure-res-hidden');
                if (hid) hid.value = '';
                row.querySelectorAll('.measure-res').forEach(function (b) {
                    b.classList.remove('active');
                });
                return;
            }
            var resBtn = ev.target.closest('.measure-res');
            if (resBtn) {
                var idx = resBtn.dataset.idx;
                var group = resBtn.parentNode;
                group.querySelectorAll('.measure-res').forEach(function (b) {
                    b.classList.remove('active');
                });
                resBtn.classList.add('active');
                var target = group.parentNode.querySelector(
                    '.measure-res-hidden[data-idx="' + idx + '"]');
                if (target) target.value = resBtn.dataset.result;
            }
        });
    }

    // === 自主檢查表單：選類型後 AJAX 載入 checklist items ===
    var inspTypeSelect = document.getElementById('inspection_type_select');
    var checklistContainer = document.getElementById('checklist_container');
    if (inspTypeSelect && checklistContainer) {
        inspTypeSelect.addEventListener('change', function () {
            var typeId = inspTypeSelect.value;
            if (!typeId) {
                checklistContainer.innerHTML = '<div class="cy-empty" style="padding: 20px;"><div class="cy-empty-text">請先選擇檢查類型</div></div>';
                return;
            }

            checklistContainer.innerHTML = '<div style="text-align: center; padding: 20px; color: var(--wb-t3);">載入中...</div>';

            fetch('/construction/inspection/get-items', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    jsonrpc: '2.0',
                    method: 'call',
                    params: { type_id: parseInt(typeId) }
                })
            })
            .then(function (res) { return res.json(); })
            .then(function (data) {
                var result = data.result || {};
                var items = result.items || [];
                var stages = result.stages || [];
                // 結果欄位：標準＝合格／有缺失／無此項（預設合格）；其他樣式照表上的欄名（是／否／不足…），
                // 預設不選、送出勾選值，檢查結果由後端換算（construction_quality self_inspection_mark.py）
                var marks = (result.layout && result.layout !== 'standard') ? (result.marks || []) : null;

                if (items.length === 0) {
                    checklistContainer.innerHTML = '<div class="cy-empty" style="padding: 20px;"><div class="cy-empty-text">此類型沒有預設檢查項目</div></div>';
                    updateSubmitCount(0, 0);
                    return;
                }

                var html = '';
                var itemIdx = 0;

                stages.forEach(function (stage) {
                    html += '<div style="font-size: 0.85rem; font-weight: 700; color: var(--wb-amber); margin: 12px 0 8px;">' + escHtml(stage.label) + '</div>';

                    items.forEach(function (item) {
                        if (item.stage_id !== stage.key) return;

                        html += '<div class="cy-card" style="margin-bottom: 8px;">';
                        html += '<div class="cy-card-body" style="padding: 12px 14px;">';
                        html += '<div style="font-weight: 700; font-size: 0.9rem; margin-bottom: 4px;">' + escHtml(item.name) + '</div>';
                        if (item.standard) {
                            html += '<div style="font-size: 0.8rem; color: var(--wb-t3); margin-bottom: 8px;">標準：' + escHtml(item.standard) + '</div>';
                        }

                        // 隱藏欄位
                        html += '<input type="hidden" name="checklist_item_id_' + itemIdx + '" value="' + item.id + '"/>';
                        html += '<input type="hidden" name="checklist_result_' + itemIdx + '" value="" class="checklist-result-hidden"/>';   // 2026-11-22（清單 QI-15）：不預先帶「合格」，沒選就是空白

                        // 三按鈕 toggle
                        html += '<div class="insp-check-group">';
                        if (marks) {
                            (item.marks || marks).forEach(function (m) {
                                html += '<button type="button" class="insp-check-btn" data-mark="' + escHtml(m.value) + '" data-result="' + escHtml(m.result) + '" data-idx="' + itemIdx + '">' + escHtml(m.label) + '</button>';
                            });
                        } else {
                            html += '<button type="button" class="insp-check-btn" data-result="pass" data-idx="' + itemIdx + '">合格</button>';
                            html += '<button type="button" class="insp-check-btn" data-result="defect" data-idx="' + itemIdx + '">有缺失</button>';
                            html += '<button type="button" class="insp-check-btn" data-result="na" data-idx="' + itemIdx + '">無此項</button>';
                        }
                        html += '</div>';

                        // 實際結果 textarea
                        html += '<div style="margin-top: 8px;">';
                        html += '<input type="text" name="checklist_actual_' + itemIdx + '" class="form-control" placeholder="實際檢查情形" style="min-height: 40px; font-size: 0.85rem;"/>';
                        html += '</div>';

                        html += '</div></div>';
                        itemIdx++;
                    });
                });

                checklistContainer.innerHTML = html;
                updateSubmitCount(0, itemIdx);

                // 綁定三按鈕事件
                checklistContainer.querySelectorAll('.insp-check-group').forEach(function (group) {
                    var btns = group.querySelectorAll('.insp-check-btn');
                    btns.forEach(function (btn) {
                        btn.addEventListener('click', function () {
                            btns.forEach(function (b) { b.classList.remove('active'); });
                            btn.classList.add('active');
                            var idx = btn.getAttribute('data-idx');
                            var hidden = checklistContainer.querySelector('input[name="checklist_result_' + idx + '"]');
                            if (hidden) hidden.value = btn.getAttribute('data-mark') || btn.getAttribute('data-result');
                            // 更新計數
                            var filled = checklistContainer.querySelectorAll('.insp-check-btn.active').length;
                            var total = checklistContainer.querySelectorAll('.insp-check-group').length;
                            updateSubmitCount(filled, total);
                            updateInspCounts();
                        });
                    });
                });

                // 初始計數
                updateInspCounts();
            })
            .catch(function () {
                checklistContainer.innerHTML = '<div class="cy-empty" style="padding: 20px;"><div class="cy-empty-text" style="color: var(--wb-red);">載入失敗</div></div>';
            });
        });
    }

    function escHtml(str) {
        var div = document.createElement('div');
        div.appendChild(document.createTextNode(str));
        return div.innerHTML;
    }

    function updateSubmitCount(filled, total) {
        var submitBtn = document.querySelector('.cy-v10-app form button[type="submit"]');
        if (submitBtn && total > 0) {
            var text = submitBtn.textContent.replace(/\s*\(\d+\/\d+\)/, '');
            submitBtn.textContent = text + ' (' + filled + '/' + total + ')';
        }
    }

    // === 14天鎖定：鎖定的日誌 disable 所有 input ===
    var lockedBanner = document.querySelector('.cy-event-card .fa-lock');
    if (lockedBanner) {
        var appForm = document.querySelector('.cy-v10-app form');
        if (appForm) {
            appForm.querySelectorAll('input, select, textarea, button[type="submit"]').forEach(function (el) {
                el.disabled = true;
                el.style.opacity = '0.6';
            });
        }
    }

    // === Lightbox（縮圖點擊 → 全螢幕看圖，支援左右滑動 / 鍵盤 / touch swipe）===
    var thumbRows = document.querySelectorAll('.cy-thumb-row');
    if (thumbRows.length) {
        // 建 lightbox DOM（只建一次，整頁共用）
        var lightbox = document.createElement('div');
        lightbox.className = 'cy-lightbox';
        lightbox.innerHTML =
            '<button type="button" class="cy-lightbox-close" aria-label="關閉">&#215;</button>' +
            '<button type="button" class="cy-lightbox-prev" aria-label="上一張">&#8249;</button>' +
            '<div class="cy-lightbox-stage"><img class="cy-lightbox-img" alt=""/></div>' +
            '<button type="button" class="cy-lightbox-next" aria-label="下一張">&#8250;</button>' +
            '<div class="cy-lightbox-counter"></div>';
        document.body.appendChild(lightbox);

        var lbImg = lightbox.querySelector('.cy-lightbox-img');
        var lbCounter = lightbox.querySelector('.cy-lightbox-counter');
        var lbPrev = lightbox.querySelector('.cy-lightbox-prev');
        var lbNext = lightbox.querySelector('.cy-lightbox-next');
        var lbClose = lightbox.querySelector('.cy-lightbox-close');
        var lbStage = lightbox.querySelector('.cy-lightbox-stage');

        var lbState = { urls: [], idx: 0 };

        function lbOpen(urls, idx) {
            lbState.urls = urls;
            lbState.idx = idx;
            lbRender();
            lightbox.classList.add('active');
            document.body.style.overflow = 'hidden';
        }
        function lbHide() {
            lightbox.classList.remove('active');
            document.body.style.overflow = '';
        }
        function lbRender() {
            if (!lbState.urls.length) return;
            lbImg.src = lbState.urls[lbState.idx];
            lbCounter.textContent = (lbState.idx + 1) + ' / ' + lbState.urls.length;
            var multi = lbState.urls.length > 1;
            lbPrev.style.visibility = multi ? 'visible' : 'hidden';
            lbNext.style.visibility = multi ? 'visible' : 'hidden';
            lbCounter.style.visibility = multi ? 'visible' : 'hidden';
        }
        function lbStep(delta) {
            if (lbState.urls.length < 2) return;
            lbState.idx = (lbState.idx + delta + lbState.urls.length) % lbState.urls.length;
            lbRender();
        }

        // 縮圖點擊綁定（每組縮圖列獨立一個 url 陣列）
        thumbRows.forEach(function (row) {
            var thumbs = Array.prototype.slice.call(row.querySelectorAll('.cy-thumb[data-full]'));
            var urls = thumbs.map(function (t) { return t.getAttribute('data-full'); });
            thumbs.forEach(function (thumb, idx) {
                thumb.addEventListener('click', function () { lbOpen(urls, idx); });
            });
        });

        lbPrev.addEventListener('click', function (e) { e.stopPropagation(); lbStep(-1); });
        lbNext.addEventListener('click', function (e) { e.stopPropagation(); lbStep(1); });
        lbClose.addEventListener('click', lbHide);
        // 點背景/舞台關閉
        lightbox.addEventListener('click', function (e) {
            if (e.target === lightbox || e.target === lbStage) lbHide();
        });
        // 鍵盤
        document.addEventListener('keydown', function (e) {
            if (!lightbox.classList.contains('active')) return;
            if (e.key === 'Escape') lbHide();
            else if (e.key === 'ArrowLeft') lbStep(-1);
            else if (e.key === 'ArrowRight') lbStep(1);
        });
        // Touch swipe
        var touchStartX = null;
        lightbox.addEventListener('touchstart', function (e) {
            touchStartX = e.changedTouches[0].clientX;
        }, { passive: true });
        lightbox.addEventListener('touchend', function (e) {
            if (touchStartX === null) return;
            var dx = e.changedTouches[0].clientX - touchStartX;
            touchStartX = null;
            if (Math.abs(dx) < 40) return;
            lbStep(dx > 0 ? -1 : 1);
        }, { passive: true });
    }

    // === 工程編號 inline edit（detail 頁基本資訊區塊） ===
    // 不受 state 限制，AJAX 寫入 supervision.project.code
    (function setupCodeInlineEdit() {
        var row = document.querySelector('.cy-info-row[data-project-id]');
        if (!row) return;
        var pid = row.getAttribute('data-project-id');
        var view = row.querySelector('.cy-code-view');
        var edit = row.querySelector('.cy-code-edit');
        var text = row.querySelector('.cy-code-text');
        var input = row.querySelector('.cy-code-input');
        var editBtn = row.querySelector('.cy-code-edit-btn');
        var saveBtn = row.querySelector('.cy-code-save-btn');
        var cancelBtn = row.querySelector('.cy-code-cancel-btn');
        if (!view || !edit || !editBtn || !saveBtn || !cancelBtn || !input) return;

        function showView() { view.style.display = ''; edit.style.display = 'none'; }
        function showEdit() { view.style.display = 'none'; edit.style.display = 'inline-flex'; }

        editBtn.addEventListener('click', function () {
            var cur = text.textContent.trim();
            input.value = (cur === '-' ? '' : cur);
            showEdit();
            input.focus();
            input.select();
        });
        cancelBtn.addEventListener('click', showView);

        function save() {
            var v = (input.value || '').trim();
            if (!v) { alert('工程編號不可為空'); input.focus(); return; }
            saveBtn.disabled = true;
            var origLabel = saveBtn.textContent;
            saveBtn.textContent = '儲存中...';
            fetch('/construction/' + pid + '/code/update', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'same-origin',
                body: JSON.stringify({ jsonrpc: '2.0', params: { code: v } }),
            }).then(function (r) { return r.json(); }).then(function (data) {
                saveBtn.disabled = false;
                saveBtn.textContent = origLabel;
                var res = data && data.result;
                if (res && res.success) {
                    text.textContent = res.code || v;
                    showView();
                } else {
                    alert((res && res.error) || '儲存失敗');
                }
            }).catch(function (err) {
                saveBtn.disabled = false;
                saveBtn.textContent = origLabel;
                alert('儲存失敗：' + err);
            });
        }
        saveBtn.addEventListener('click', save);
        input.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') { e.preventDefault(); save(); }
            else if (e.key === 'Escape') { e.preventDefault(); showView(); }
        });
    })();

    // === v11 Drawer 開關 fallback ===
    // Odoo 18 portal 此環境 BS5 JS 沒載入(dobtor_doc_editor asset error 阻斷 frontend bundle),
    // data-bs-toggle="offcanvas" 不會自動 work。所以 vanilla JS 接管:
    // 觸發 .cy-hud-menu-avatar (或任何 [data-bs-toggle=offcanvas][data-bs-target=#cyDrawer])
    // 關閉:✕ / backdrop / ESC
    // 視覺(滑入/translateX/visibility):BS5 CSS 有載入,我們加 .show class 即可
    (function setupDrawerVanilla() {
        var drawer = document.getElementById('cyDrawer');
        if (!drawer) return;

        // 移到 body root level 避免 .cy-v10-app stacking context 把 drawer 困住,
        // 否則 backdrop(append 在 body root)會蓋過 drawer 即使 drawer z-index 較高
        if (drawer.parentElement !== document.body) {
            document.body.appendChild(drawer);
        }

        // BS5 CSS 沒給 backdrop element,自己建一個並附在 body
        var backdrop = document.createElement('div');
        backdrop.className = 'offcanvas-backdrop fade';
        backdrop.style.display = 'none';
        document.body.appendChild(backdrop);

        function openDrawer() {
            drawer.classList.add('show');
            drawer.style.visibility = 'visible';
            drawer.style.transform = 'translateX(0)';
            drawer.removeAttribute('aria-hidden');
            backdrop.style.display = 'block';
            // force reflow 才能讓 fade-in 動畫運作
            void backdrop.offsetWidth;
            backdrop.classList.add('show');
            document.body.classList.add('cy-drawer-open');
            document.body.style.overflow = 'hidden';
        }
        function closeDrawer() {
            drawer.classList.remove('show');
            drawer.style.transform = '';
            drawer.setAttribute('aria-hidden', 'true');
            backdrop.classList.remove('show');
            setTimeout(function () {
                drawer.style.visibility = '';
                backdrop.style.display = 'none';
            }, 300);
            document.body.classList.remove('cy-drawer-open');
            document.body.style.overflow = '';
        }

        document.querySelectorAll('[data-bs-toggle="offcanvas"][data-bs-target="#cyDrawer"]').forEach(function (btn) {
            btn.addEventListener('click', function (e) {
                e.preventDefault();
                e.stopImmediatePropagation();
                openDrawer();
            });
        });
        drawer.querySelectorAll('[data-bs-dismiss="offcanvas"]').forEach(function (btn) {
            btn.addEventListener('click', function (e) {
                e.preventDefault();
                e.stopImmediatePropagation();
                closeDrawer();
            });
        });
        backdrop.addEventListener('click', closeDrawer);
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && drawer.classList.contains('show')) {
                closeDrawer();
            }
        });

        // === Drawer placeholder 項目點擊 alert(使用說明/意見回饋/關於/通知設定)===
        drawer.querySelectorAll('[data-cy-drawer-todo]').forEach(function (a) {
            a.addEventListener('click', function (e) {
                e.preventDefault();
                alert(a.getAttribute('data-cy-drawer-todo'));
            });
        });
    })();

    // === 外觀：換皮膚（2026-12-23）===
    // 皮膚只是 <html data-skin="代號">（空＝原版），樣式都在 static/src/css/skins/。
    // 點了先換畫面再存；沒存成功就換回原來那一款並說明。連點時照順序一筆一筆存，最後點的那一款算數。
    (function setupSkinPicker() {
        var box = document.getElementById('cySkinPicker');
        if (!box) return;
        var root = document.documentElement;
        var toggle = document.getElementById('cySkinToggle');
        var aux = document.getElementById('cySkinName');
        var status = document.getElementById('cySkinStatus');
        var opts = Array.prototype.slice.call(box.querySelectorAll('[data-skin-code]'));
        var saved = root.getAttribute('data-skin') || '';
        var wanted = saved;
        var queue = Promise.resolve();
        // 太舊的瀏覽器（檔案最上面的 skinsSupported）：六張預覽收起來，只留一句說明
        var tooOld = !skinsSupported();
        if (tooOld) {
            var grid = box.querySelector('.cy-skin-grid');
            if (grid) grid.hidden = true;
            if (status) status.textContent = '這個瀏覽器的版本比較舊，只能用原版的外觀。';
        }

        // 夾在句子裡的表情符號：原版不包 span（多一層，後面的字會位移不到一像素），有皮膚才包一層給樣式換成線條圖示。
        // 伺服器照「載入當時」的皮膚輸出；當場切換時由這裡補包或拆掉，結果跟重新整理後的結構一樣。
        // 父層記號 data-ic-lead="圖示代號|表情符號" 寫在 views/ 裡。
        function leadIcons(on) {
            Array.prototype.forEach.call(document.querySelectorAll('[data-ic-lead]'), function (p) {
                var spec = (p.getAttribute('data-ic-lead') || '').split('|');
                var old = null, n;
                for (n = p.firstChild; n; n = n.nextSibling) {
                    if (n.nodeType === 1 && n.hasAttribute('data-ic-w')) { old = n; break; }
                }
                if (on && !old && spec[1]) {
                    for (n = p.firstChild; n; n = n.nextSibling) {
                        if (n.nodeType !== 3) continue;
                        var at = n.nodeValue.indexOf(spec[1]);
                        if (at < 0) continue;
                        var rest = n.splitText(at);
                        rest.nodeValue = rest.nodeValue.slice(spec[1].length);
                        var sp = document.createElement('span');
                        sp.setAttribute('data-ic', spec[0]);
                        sp.setAttribute('data-ic-w', '1');
                        sp.textContent = spec[1];
                        p.insertBefore(sp, rest);
                        break;
                    }
                } else if (!on && old) {
                    p.replaceChild(document.createTextNode(old.textContent), old);
                    p.normalize();
                }
            });
        }

        function show(code) {
            if (code) { root.setAttribute('data-skin', code); } else { root.removeAttribute('data-skin'); }
            leadIcons(!!code);
            opts.forEach(function (o) {
                var on = o.getAttribute('data-skin-code') === code;
                o.setAttribute('aria-checked', on ? 'true' : 'false');
                o.tabIndex = on ? 0 : -1;
                if (on && aux) aux.textContent = o.getAttribute('data-skin-name');
            });
            // 地圖、圖表照新的尺寸重排
            window.dispatchEvent(new Event('resize'));
        }

        function save(code) {
            return fetch('/construction/skin', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ jsonrpc: '2.0', method: 'call', params: { skin: code } }),
                keepalive: true,            // 保險：點完馬上換頁（訊號慢的工地）也要存到——離開這一頁時還沒送出的請求可能被瀏覽器取消
            }).then(function (res) { return res.json(); }).then(function (data) {
                if (!data.result || !data.result.ok) throw new Error('not saved');
                saved = code;
                if (wanted === code) rememberSkin(code);   // 之後按上一頁回到舊畫面，要跟上這一款
                if (status && wanted === code) status.textContent = '已換好，下次登入也是這個外觀';
                // 水位圖的顏色是載入時畫死在畫布上的：存好之後重開這一頁
                if (wanted === code && document.querySelector('.cy-v10-app canvas')) window.location.reload();
            }).catch(function () {
                if (wanted !== code) return;          // 後面又點了別款，看那一款的結果
                wanted = saved;
                show(saved);
                rememberSkin(saved);
                if (status) status.textContent = '沒有存成功，已換回原來的外觀，請再試一次';
            });
        }

        function choose(code) {
            if (tooOld || code === wanted) return;
            wanted = code;
            show(code);
            rememberSkin(code);             // 先記：還沒存完就按上一頁，回去的那一頁也要跟上
            if (status) status.textContent = '儲存中…';
            queue = queue.then(function () { return save(code); });
        }

        opts.forEach(function (o, i) {
            o.addEventListener('click', function () { choose(o.getAttribute('data-skin-code')); });
            o.addEventListener('keydown', function (e) {
                var step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
                if (!step) return;
                e.preventDefault();
                var next = opts[(i + step + opts.length) % opts.length];
                choose(next.getAttribute('data-skin-code'));
                next.focus();
            });
        });
        if (toggle) {
            toggle.addEventListener('click', function () {
                box.hidden = !box.hidden;
                toggle.setAttribute('aria-expanded', box.hidden ? 'false' : 'true');
                if (!box.hidden) box.scrollIntoView({ block: 'nearest' });
            });
        }
        show(saved);
    })();

    // === v11.1 HUD 工程下拉切換器 ===
    // 點 .cy-switcher-btn 展開 menu;再次點擊 / Esc / 外部點擊 / 視窗 resize 關閉。
    (function setupProjectSwitcher() {
        var switchers = document.querySelectorAll('.cy-switcher');
        if (!switchers.length) { return; }

        function closeAll(except) {
            switchers.forEach(function (sw) {
                if (sw === except) { return; }
                sw.classList.remove('is-open');
                var btn = sw.querySelector('.cy-switcher-btn');
                var menu = sw.querySelector('.cy-switcher-menu');
                if (btn) { btn.setAttribute('aria-expanded', 'false'); }
                if (menu) { menu.hidden = true; }
            });
        }

        switchers.forEach(function (sw) {
            var btn = sw.querySelector('.cy-switcher-btn');
            var menu = sw.querySelector('.cy-switcher-menu');
            if (!btn || !menu) { return; }
            btn.addEventListener('click', function (e) {
                e.stopPropagation();
                var willOpen = !sw.classList.contains('is-open');
                closeAll(willOpen ? sw : null);
                if (willOpen) {
                    sw.classList.add('is-open');
                    btn.setAttribute('aria-expanded', 'true');
                    menu.hidden = false;
                } else {
                    sw.classList.remove('is-open');
                    btn.setAttribute('aria-expanded', 'false');
                    menu.hidden = true;
                }
            });
            // menu 內點擊不應冒泡到 document 觸發 closeAll
            menu.addEventListener('click', function (e) {
                e.stopPropagation();
            });
        });

        document.addEventListener('click', function () { closeAll(null); });
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape') { closeAll(null); }
        });
        window.addEventListener('resize', function () { closeAll(null); });
    })();

    } // end initPortalV10

    // 安全的 DOM ready 檢查：涵蓋所有載入時機
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initPortalV10);
    } else {
        // DOM 已載入（interactive 或 complete），直接執行
        initPortalV10();
    }
})();
