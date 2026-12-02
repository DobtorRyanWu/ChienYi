/**
 * 前台時程橫條（甘特圖第四段）——原生 JS，不用任何前端框架。
 * 模板 views/portal_timeline_templates.xml；橫條位置伺服器已經算好。
 * 這裡只做四件事，沒有這支 JS 圖與文字照樣完整：
 *   1. 一進頁面把「今天」捲進畫面（早就完工的工程改捲到最後一條橫條）；
 *   2.「回到今天」按鈕；
 *   3. 點橫條或圓點，在畫面下方顯示那一條的日期明細（手機沒有滑鼠停留可以看提示）；
 *   4. 某一列的橫條整條在畫面外時，那一列出現箭頭，點了捲過去（手機畫面窄，不然那一列看起來是空的）。
 */
(function () {
    'use strict';

    // 捲過去時，那一天放在看得到的寬度的這個比例（過去的看得多、未來的看得少；與後台時程圖相同）
    var FOCUS_VIEW_RATIO = 0.7;
    var FULL_PERCENT = 100;
    var SELECTED_CLASS = 'cy-tl-on';
    var OFF_LEFT = 'left';
    var OFF_RIGHT = 'right';
    var OFF_SCROLL_MARGIN = 24;     // 點箭頭捲過去後，橫條的那一端離看得到的時間軸邊緣多遠

    function makeArrow(side) {
        var button = document.createElement('button');
        button.type = 'button';
        button.className = 'cy-tl-off cy-tl-off-' + side;
        button.textContent = side === OFF_LEFT ? '‹' : '›';
        button.setAttribute('aria-label', side === OFF_LEFT ? '橫條在左邊，點一下捲過去' : '橫條在右邊，點一下捲過去');
        button.setAttribute('data-cy-tl-off', side);
        return button;
    }

    function setupChart(chart) {
        var scroller = chart.querySelector('.cy-tl-scroll');
        // 表頭那一列：左邊是名稱欄、右邊是時間軸，拿它們量寬度
        var headLabel = chart.querySelector('.cy-tl-head > .cy-tl-label');
        var headTime = chart.querySelector('.cy-tl-head > .cy-tl-time');
        if (!scroller || !headLabel || !headTime) { return; }

        // 名稱欄固定在左邊、蓋住時間軸的最左一段：看得到的時間軸寬度＝捲動區寬度扣掉名稱欄
        function visibleTimeWidth() {
            return Math.max(0, scroller.clientWidth - headLabel.offsetWidth);
        }

        // ── 橫條在畫面外的箭頭 ──────────────────────────────────────────
        // 每一列記下它的橫條與圓點最左、最右在哪（細線不算：它疊在粗橫條上）
        var tracks = [];
        Array.prototype.forEach.call(chart.querySelectorAll('.cy-tl-track'), function (track) {
            var marks = track.querySelectorAll('.cy-tl-bar:not(.cy-tl-thin), .cy-tl-marker');
            if (!marks.length) { return; }
            track.appendChild(makeArrow(OFF_LEFT));
            track.appendChild(makeArrow(OFF_RIGHT));
            tracks.push({ el: track, marks: marks, min: 0, max: 0 });
        });

        function measureTracks() {
            tracks.forEach(function (item) {
                // 收合起來的泳道量不到位置：留著上一次量到的
                if (!item.el.offsetParent) { return; }
                var min = Infinity;
                var max = -Infinity;
                Array.prototype.forEach.call(item.marks, function (mark) {
                    min = Math.min(min, mark.offsetLeft);
                    max = Math.max(max, mark.offsetLeft + mark.offsetWidth);
                });
                item.min = min;
                item.max = max;
            });
        }

        function markOffscreen() {
            // 位置都以時間軸的左緣為 0（軌道裡橫條的 offsetLeft 就是這個座標）
            var viewLeft = scroller.scrollLeft;
            var viewRight = viewLeft + visibleTimeWidth();
            tracks.forEach(function (item) {
                var off = item.max <= viewLeft ? OFF_LEFT : (item.min >= viewRight ? OFF_RIGHT : '');
                if (off) {
                    item.el.setAttribute('data-off', off);
                } else {
                    item.el.removeAttribute('data-off');
                }
            });
        }

        var frame = null;
        function scheduleMark() {
            if (frame) { return; }
            frame = window.requestAnimationFrame(function () {
                frame = null;
                markOffscreen();
            });
        }

        function scrollToTrack(track, side) {
            var item = null;
            tracks.forEach(function (entry) { if (entry.el === track) { item = entry; } });
            if (!item) { return; }
            // 橫條在左邊：把它的結尾捲到畫面右側；在右邊：把它的開頭捲到畫面左側
            var x = side === OFF_LEFT
                ? item.max - visibleTimeWidth() + OFF_SCROLL_MARGIN
                : item.min - OFF_SCROLL_MARGIN;
            scroller.scrollLeft = Math.max(0, x);
            markOffscreen();
        }

        // ── 一開始捲到哪、回到今天 ──────────────────────────────────────
        function scrollToPercent(percent) {
            var x = headTime.offsetWidth * percent / FULL_PERCENT - visibleTimeWidth() * FOCUS_VIEW_RATIO;
            scroller.scrollLeft = Math.max(0, x);
            markOffscreen();
        }
        measureTracks();
        scrollToPercent(parseFloat(chart.getAttribute('data-focus')) || 0);
        scroller.addEventListener('scroll', scheduleMark, { passive: true });
        window.addEventListener('resize', function () {
            measureTracks();
            scheduleMark();
        });
        // 展開收合過的泳道：那幾列現在才量得到
        chart.addEventListener('toggle', function () {
            measureTracks();
            markOffscreen();
        }, true);

        var todayButton = chart.querySelector('[data-cy-tl-today]');
        if (todayButton) {
            todayButton.hidden = false;
            todayButton.addEventListener('click', function () {
                scrollToPercent(parseFloat(chart.getAttribute('data-today')) || 0);
            });
        }

        // ── 點橫條：顯示日期明細 ────────────────────────────────────────
        var tip = chart.querySelector('.cy-tl-tip');
        var tipTitle = tip && tip.querySelector('.cy-tl-tip-title');
        var tipLines = tip && tip.querySelector('.cy-tl-tip-lines');
        var selected = null;

        function closeTip() {
            if (tip) { tip.hidden = true; }
            if (selected) { selected.classList.remove(SELECTED_CLASS); }
            selected = null;
        }

        function openTip(mark) {
            var data = null;
            try { data = JSON.parse(mark.getAttribute('data-tip')); } catch (e) { data = null; }
            if (!data || !tip) { return; }
            closeTip();
            // 內容一律用 textContent 放進去（單據名稱是使用者打的字，不能當成標籤）
            tipTitle.textContent = data.title || '';
            while (tipLines.firstChild) { tipLines.removeChild(tipLines.firstChild); }
            (data.lines || []).forEach(function (line) {
                var row = document.createElement('div');
                row.className = 'cy-tl-tip-line';
                var name = document.createElement('span');
                name.textContent = line[0];
                var value = document.createElement('span');
                value.textContent = line[1];
                row.appendChild(name);
                row.appendChild(value);
                tipLines.appendChild(row);
            });
            tip.hidden = false;
            mark.classList.add(SELECTED_CLASS);
            selected = mark;
        }

        chart.addEventListener('click', function (ev) {
            var arrow = ev.target.closest('[data-cy-tl-off]');
            if (arrow) {
                scrollToTrack(arrow.parentNode, arrow.getAttribute('data-cy-tl-off'));
                return;
            }
            if (ev.target.closest('[data-cy-tl-tip-close]')) {
                closeTip();
                return;
            }
            var mark = ev.target.closest('[data-tip]');
            if (!mark) { return; }
            // 再點同一條＝關掉
            if (mark === selected) { closeTip(); } else { openTip(mark); }
        });
        document.addEventListener('keydown', function (ev) {
            if (ev.key === 'Escape') { closeTip(); }
        });
    }

    function init() {
        Array.prototype.forEach.call(document.querySelectorAll('.cy-tl'), setupChart);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
