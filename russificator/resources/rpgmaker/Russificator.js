//=============================================================================
// Russificator.js — добавлен русификатором игр (Game Russificator)
//=============================================================================
/*:
 * @plugindesc Русификатор: перенос слов и подгонка шрифта под русский текст.
 * @author Game Russificator
 * @help
 * Добавлен автоматически при русификации игры. Настраивать не нужно.
 *
 * Русский текст длиннее английского. Плагин:
 *  - переносит слово на новую строку, если оно не помещается в окно сообщения,
 *    прокручиваемого текста или справки (движок сам откроет следующую страницу);
 *  - уменьшает шрифт описания в окне справки (до 60%), если оно не влезает;
 *  - уменьшает шрифт строки журнала боя, если она шире окна;
 *  - переводит по словарю (Russificator_dict.json) надписи, которые игра собирает
 *    в коде плагинов и скриптах, а не хранит в файлах данных; надписи, которых
 *    в словаре нет, записывает в Russificator_missed.json — программа переведёт
 *    их при следующей русификации.
 * Пока текст помещается, ничего не меняется. Любая ошибка внутри плагина
 * возвращает стандартное поведение движка.
 *
 * Alt+T — показать оригинал реплик и выборов (и обратно, со следующей реплики).
 *
 * @param credit
 * @text Надпись о программе
 * @desc Строка в углу титульного экрана (только в русификаторах «для друзей»).
 * @default
 */

(function () {
    'use strict';

    var MZ = typeof Utils !== 'undefined' && Utils.RPGMAKER_NAME === 'MZ';
    var MIN_SCALE = 0.6;
    var ESCAPE_TAIL = /(?:\x1b(?:[A-Z]+(?:\[[^\]]*\]|<[^>]*>)?|[\$\.\|\^!><\{\}\\]))+$/i;

    function contentsWidth(win) {
        if (win.contentsWidth) return win.contentsWidth();
        return win.innerWidth || (win.contents ? win.contents.width : 0);
    }

    // символ перед позицией i, не считая управляющих кодов (\C[2] и т.п.)
    function previousChar(text, i) {
        var before = text.slice(Math.max(0, i - 48), i);
        var m = ESCAPE_TAIL.exec(before);
        var j = m ? i - m[0].length : i;
        return j > 0 ? text.charAt(j - 1) : '\n';
    }

    function isWordStart(text, i) {
        var c = text.charAt(i);
        if (!c || c === ' ' || c === '\n' || c === '\x1b' || c.charCodeAt(0) < 0x20) return false;
        var p = previousChar(text, i);
        return p === ' ' || p === '\n';
    }

    function wordAt(text, i) {
        var m = /^[^\s\x1b]+/.exec(text.slice(i));
        return m ? m[0] : '';
    }

    // ---------- перенос слов ----------

    if (!MZ) {
        var _processNormalCharacter = Window_Base.prototype.processNormalCharacter;
        Window_Base.prototype.processNormalCharacter = function (textState) {
            try {
                if (this._rusWrap && textState && typeof textState.text === 'string') {
                    var i = textState.index, t = textState.text;
                    if (isWordStart(t, i) && textState.x > textState.left) {
                        var w = this.textWidth(wordAt(t, i));
                        if (textState.x + w > contentsWidth(this)) {
                            // вставляем обычный перевод строки: движок обработает его сам
                            // (в окне сообщения — с новой страницей, если строки кончились)
                            textState.text = t.slice(0, i) + '\n' + t.slice(i);
                            return;
                        }
                    }
                }
            } catch (e) {
                // стандартное поведение
            }
            _processNormalCharacter.call(this, textState);
        };
    } else {
        var _processCharacter = Window_Base.prototype.processCharacter;
        Window_Base.prototype.processCharacter = function (textState) {
            try {
                if (this._rusWrap && textState && !textState.rtl && typeof textState.text === 'string') {
                    var i = textState.index, t = textState.text;
                    if (isWordStart(t, i)) {
                        this.flushTextState(textState);
                        if (textState.x > textState.startX) {
                            var w = this.textWidth(wordAt(t, i));
                            if (textState.x + w > contentsWidth(this)) {
                                textState.text = t.slice(0, i) + '\n' + t.slice(i);
                            }
                        }
                    }
                }
            } catch (e) {
                // стандартное поведение
            }
            _processCharacter.call(this, textState);
        };
    }

    [typeof Window_Message !== 'undefined' ? Window_Message : null,
     typeof Window_ScrollText !== 'undefined' ? Window_ScrollText : null,
     typeof Window_Help !== 'undefined' ? Window_Help : null].forEach(function (cls) {
        if (cls) cls.prototype._rusWrap = true;
    });

    // ---------- подгонка размера шрифта ----------

    var _resetFontSettings = Window_Base.prototype.resetFontSettings;
    Window_Base.prototype.resetFontSettings = function () {
        _resetFontSettings.call(this);
        if (this._rusFontSize && this.contents) this.contents.fontSize = this._rusFontSize;
    };

    function baseFontSize(win) {
        if (MZ) return $gameSystem.mainFontSize();
        return win.standardFontSize();
    }

    function lineHeightFor(win, size) {
        if (MZ) return size + Math.max(0, win.lineHeight() - $gameSystem.mainFontSize());
        return size + 8;
    }

    function plainText(win, text) {
        var conv = win.convertEscapeCharacters(String(text || ''));
        conv = conv.replace(/\x1bI\[\d+\]/gi, '　　');
        return conv.replace(/\x1b[A-Z]+(?:\[[^\]]*\]|<[^>]*>)?/gi, '').replace(/\x1b./g, '');
    }

    function countLines(win, text, size, limit) {
        var saved = win.contents.fontSize;
        win.contents.fontSize = size;
        var lines = 0;
        plainText(win, text).split('\n').forEach(function (para) {
            var x = 0;
            lines++;
            para.split(' ').forEach(function (word, k) {
                var w = win.textWidth((k > 0 ? ' ' : '') + word);
                if (x > 0 && x + w > limit) {
                    lines++;
                    x = win.textWidth(word);
                } else {
                    x += w;
                }
            });
        });
        win.contents.fontSize = saved;
        return lines;
    }

    if (typeof Window_Help !== 'undefined') {
        var _helpRefresh = Window_Help.prototype.refresh;
        Window_Help.prototype.refresh = function () {
            this._rusFontSize = 0;
            try {
                if (this.contents && this._text) {
                    var base = baseFontSize(this);
                    var height = MZ ? this.innerHeight : this.contentsHeight();
                    var limit = contentsWidth(this) - 16;
                    var size = base, min = Math.floor(base * MIN_SCALE);
                    while (size > min && countLines(this, this._text, size, limit) * lineHeightFor(this, size) > height) {
                        size--;
                    }
                    if (size < base) this._rusFontSize = size;
                }
            } catch (e) {
                this._rusFontSize = 0;
            }
            _helpRefresh.call(this);
        };
    }

    // ---------- надпись о программе (только в русификаторах «для друзей») ----------

    var params = {};
    try {
        if (typeof PluginManager !== 'undefined' && PluginManager.parameters) {
            params = PluginManager.parameters('Russificator') || {};
        }
    } catch (e) {
        params = {};
    }
    var CREDIT = String(params.credit || '');

    if (CREDIT && typeof Scene_Title !== 'undefined') {
        var _titleCreate = Scene_Title.prototype.create;
        Scene_Title.prototype.create = function () {
            _titleCreate.apply(this, arguments);
            try {
                var w = Graphics.width, size = Math.max(12, Math.round(Graphics.height / 42)), h = size + 14;
                var bmp = new Bitmap(w, h);
                bmp.fontSize = size;
                if (MZ && $gameSystem && $gameSystem.mainFontFace) bmp.fontFace = $gameSystem.mainFontFace();
                bmp.textColor = 'rgba(255,255,255,0.85)';
                bmp.outlineColor = 'rgba(0,0,0,0.65)';
                bmp.outlineWidth = 3;
                bmp.drawText(CREDIT, 0, 0, w - 14, h, 'right');
                var sprite = new Sprite(bmp);
                sprite.y = Graphics.height - h - 2;
                this.addChild(sprite);
            } catch (e) {
                // надпись необязательна
            }
        };
    }

    // ---------- Alt+T: перевод / оригинал ----------

    var ORIG = null, SHOW_ORIG = false;
    try {
        var xhr = new XMLHttpRequest();
        xhr.open('GET', 'js/plugins/Russificator_orig.json');
        xhr.overrideMimeType('application/json');
        xhr.onload = function () {
            if (xhr.status < 400) {
                try { ORIG = JSON.parse(xhr.responseText); } catch (e) { ORIG = null; }
            }
        };
        xhr.onerror = function () { ORIG = null; };
        xhr.send();
    } catch (e) {
        ORIG = null;
    }

    function orig(map, s) {
        return SHOW_ORIG && ORIG && ORIG[map] && Object.prototype.hasOwnProperty.call(ORIG[map], s) ? ORIG[map][s] : s;
    }

    if (typeof Game_Message !== 'undefined') {
        var _allText = Game_Message.prototype.allText;
        Game_Message.prototype.allText = function () {
            var t = _allText.apply(this, arguments);
            try { return orig('m', t); } catch (e) { return t; }
        };
        var _choices = Game_Message.prototype.choices;
        Game_Message.prototype.choices = function () {
            var c = _choices.apply(this, arguments);
            try { return SHOW_ORIG && c && c.map ? c.map(function (s) { return orig('c', s); }) : c; } catch (e) { return c; }
        };
    }

    function toast(text) {
        try {
            var el = document.getElementById('russificator-toast');
            if (!el) {
                el = document.createElement('div');
                el.id = 'russificator-toast';
                el.style.cssText = 'position:fixed;top:12px;right:12px;z-index:99999;padding:8px 14px;border-radius:8px;' +
                    'background:rgba(14,16,24,.88);color:#f5f6fa;font:14px sans-serif;pointer-events:none;transition:opacity .4s';
                document.body.appendChild(el);
            }
            el.textContent = text;
            el.style.opacity = '1';
            clearTimeout(el._t);
            el._t = setTimeout(function () { el.style.opacity = '0'; }, 1800);
        } catch (e) {
            // без подсказки
        }
    }

    if (typeof document !== 'undefined') {
        document.addEventListener('keydown', function (e) {
            if (e.altKey && !e.ctrlKey && e.keyCode === 84) {
                SHOW_ORIG = !SHOW_ORIG;
                toast(SHOW_ORIG ? 'Оригинал · Alt+T — перевод' : 'Перевод · Alt+T — оригинал');
                e.preventDefault();
            }
        });
    }

    // ---------- словарь надписей из кода и плагинов ----------
    //
    // Надписи, которых нет в файлах данных (их собирает код плагинов и скрипты событий),
    // переводятся в момент показа по словарю Russificator_dict.json: точное совпадение,
    // совпадение без пробелов по краям, шаблон со вставками («Gold: %1»), построчно.
    // Чего в словаре не нашлось — попадает в журнал Russificator_missed.json: при следующей
    // русификации программа переведёт и эти строки. Логика игры не затрагивается — меняется
    // только то, что рисуется на экране.

    var DICT = null, TPL = [], CACHE = Object.create(null), CACHE_N = 0, BUSY = 0, PARTIAL = false;
    var JOURNAL = null, MISSED = Object.create(null), MISSED_LIST = [], MISSED_DIRTY = false, MISSED_MAX = 5000;
    var has = Object.prototype.hasOwnProperty;
    var SRC_LETTER = /[A-Za-z\u00C0-\u024F\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF]/;
    var SRC_WORD = /[A-Za-z\u00C0-\u024F]{2}|[\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF]/;
    var CYRILLIC = /[\u0400-\u04FF]/;
    var EDGES = /^(\s*)([\s\S]*?)(\s*)$/;
    var TAIL_MARKS = /^([\s\S]*?[^\s:\uFF1A.!?\u2026])([\s:\uFF1A.!?\u2026]+)$/;

    function pluginFile(name) {
        try {
            if (typeof require !== 'function' || typeof process === 'undefined') return null;
            var path = require('path'), base = null;
            if (process.mainModule && process.mainModule.filename) base = path.dirname(process.mainModule.filename);
            if (!base) {
                base = decodeURIComponent(window.location.pathname.replace(/\/[^\/]*$/, ''));
                if (/^\/[A-Za-z]:/.test(base)) base = base.slice(1);
            }
            return path.join(base, 'js', 'plugins', name);
        } catch (e) {
            return null;
        }
    }

    function readText(name) {
        var file = pluginFile(name);
        if (file) {
            try { return require('fs').readFileSync(file, 'utf8'); } catch (e) { /* ниже — через страницу */ }
        }
        try {
            var x = new XMLHttpRequest();
            x.open('GET', 'js/plugins/' + name, false);
            x.overrideMimeType('application/json');
            x.send();
            if (x.status < 400 && x.responseText) return x.responseText;
        } catch (e2) {
            // словаря нет — плагин работает как раньше
        }
        return null;
    }

    function parse(text) {
        if (!text) return null;
        try { return JSON.parse(text.charCodeAt(0) === 0xFEFF ? text.slice(1) : text); } catch (e) { return null; }
    }

    function escapeRe(s) {
        return s.replace(/[.*+?^${}()|[\]\\\/]/g, '\\$&');
    }

    function compile(T) {
        var re = '^', nums = [], last = 0, m, rx = /%(\d+)/g;
        while ((m = rx.exec(T.s))) {
            re += escapeRe(T.s.slice(last, m.index)) + '([^\\n]{0,80}?)';
            nums.push(m[1]);
            last = m.index + m[0].length;
        }
        T.re = new RegExp(re + escapeRe(T.s.slice(last)) + '$');
        T.n = nums;
    }

    function exact(s) {
        return has.call(DICT, s) && typeof DICT[s] === 'string' ? DICT[s] : null;
    }

    // точное совпадение или совпадение без пробелов по краям
    function lookup(s) {
        var r = exact(s);
        if (r !== null) return r;
        var m = EDGES.exec(s);
        if (!m || m[2] === s || m[2].length < 2) return null;
        r = exact(m[2]);
        return r === null ? null : m[1] + r + m[3];
    }

    function byTemplate(s) {
        for (var i = 0; i < TPL.length; i++) {
            var T = TPL[i];
            if (s.indexOf(T.k) < 0) continue;
            if (!T.re) compile(T);
            var m = T.re.exec(s);
            if (!m) continue;
            var vals = {}, raws = {}, ok = true;
            for (var j = 0; j < T.n.length; j++) {
                var n = T.n[j], v = m[j + 1];
                if (has.call(raws, n)) {
                    if (raws[n] !== v) { ok = false; break; }
                    continue;
                }
                var x = v.length > 1 && SRC_LETTER.test(v) ? lookup(v) : null;
                // вставка — непереведённая фраза из нескольких слов: скорее всего, это чужой шаблон
                if (x === null && SRC_WORD.test(v) && !CYRILLIC.test(v) && /\S\s+\S/.test(v)) { ok = false; break; }
                raws[n] = v;
                vals[n] = x === null ? v : x;
            }
            if (!ok) continue;
            return T.t.replace(/%(\d+)/g, function (all, k) { return has.call(vals, k) ? vals[k] : all; });
        }
        return null;
    }

    function find(s) {
        var r = lookup(s);
        if (r !== null) return r;
        var m = EDGES.exec(s);
        if (m && m[2].length > 1 && TPL.length) {
            r = byTemplate(m[2]);
            if (r !== null) return m[1] + r + m[3];
        }
        var p = TAIL_MARKS.exec(s);                 // «Attack:» — в словаре «Attack»
        if (p && p[1].length > 1) {
            r = lookup(p[1]);
            if (r !== null) return r + p[2];
        }
        if (s.indexOf('\n') < 0) return null;
        var lines = s.split('\n'), hit = 0;
        for (var i = 0; i < lines.length; i++) {
            var ln = lines[i];
            if (ln.length < 2 || !SRC_LETTER.test(ln)) continue;
            var x = lookup(ln);
            if (x === null) {
                var e = EDGES.exec(ln);
                x = e && e[2].length > 1 && TPL.length ? byTemplate(e[2]) : null;
                if (x !== null) x = e[1] + x + e[3];
            }
            if (x === null) {
                if (!CYRILLIC.test(ln)) PARTIAL = true;
            } else {
                lines[i] = x;
                hit++;
            }
        }
        return hit ? lines.join('\n') : null;
    }

    function miss(s) {
        if (!JOURNAL || s.length > 600 || CYRILLIC.test(s) || !SRC_WORD.test(s)) return;
        var key = s.replace(/\d+/g, '0');           // «Time: 12:34» и «Time: 12:35» — одна запись
        if (MISSED[key] || MISSED_LIST.length >= MISSED_MAX) return;
        MISSED[key] = 1;
        MISSED_LIST.push(s);
        MISSED_DIRTY = true;
    }

    // перевод надписи для показа; quiet — не записывать пропуск в журнал
    function tr(s, quiet) {
        if (DICT === null || BUSY || SHOW_ORIG || typeof s !== 'string') return s;
        var n = s.length;
        if (n < 2 || n > 2400 || s.indexOf('\x1b') >= 0 || !SRC_LETTER.test(s)) return s;
        var c = CACHE[s];
        if (c !== undefined) return c === 0 ? s : c;
        var out = null;
        PARTIAL = false;
        try { out = find(s); } catch (e) { out = null; }
        var journal = out === null || PARTIAL;
        if (out !== null || !quiet) {
            if (++CACHE_N > 20000) { CACHE = Object.create(null); CACHE_N = 0; }
            CACHE[s] = out === null ? 0 : out;
        }
        if (journal && !quiet) miss(s);
        return out === null ? s : out;
    }

    function flushMissed(sync) {
        if (!JOURNAL || !MISSED_DIRTY) return;
        MISSED_DIRTY = false;
        try {
            var fs = require('fs'), body = JSON.stringify({ version: 1, strings: MISSED_LIST });
            if (sync) fs.writeFileSync(JOURNAL, body, 'utf8');
            else fs.writeFile(JOURNAL, body, 'utf8', function () { /* не удалось — не страшно */ });
        } catch (e) {
            JOURNAL = null;
        }
    }

    function wrap(proto, name, make) {
        try {
            if (proto && typeof proto[name] === 'function') proto[name] = make(proto[name]);
        } catch (e) {
            // метода нет — пропускаем
        }
    }

    // Стандартные MV и MZ выводят состояния прямо из кода, минуя System.json.
    // Меняем только результат отрисовки переключателя. Вне этого окна ON и OFF
    // могут быть ключами, именами или фрагментами текста.
    if (typeof Window_Options !== 'undefined' && Window_Options) {
        wrap(Window_Options.prototype, 'booleanStatusText', function (prev) {
            return function (value) {
                var text = prev.apply(this, arguments);
                if (!SHOW_ORIG) {
                    if (value === true && text === 'ON') return 'Вкл.';
                    if (value === false && text === 'OFF') return 'Выкл.';
                }
                return text;
            };
        });
    }

    try {
        var dictData = parse(readText('Russificator_dict.json'));
        if (dictData && dictData.d && typeof dictData.d === 'object') {
            DICT = dictData.d;
            var tlist = dictData.t && dictData.t.length ? dictData.t : [];
            for (var ti = 0; ti < tlist.length; ti++) {
                var tsrc = String(tlist[ti][0]), tparts = tsrc.split(/%\d+/), tkey = '';
                for (var tj = 0; tj < tparts.length; tj++) if (tparts[tj].length > tkey.length) tkey = tparts[tj];
                if (tkey.length >= 2 && typeof tlist[ti][1] === 'string') {
                    TPL.push({ k: tkey, s: tsrc, t: tlist[ti][1], re: null, n: null });
                }
            }
        }
    } catch (e) {
        DICT = null;
    }

    if (DICT !== null) {
        // журнал ведётся, только если программа положила его рядом (тогда откат его и уберёт)
        try {
            var jfile = pluginFile('Russificator_missed.json');
            if (jfile && require('fs').existsSync(jfile)) {
                var old = parse(require('fs').readFileSync(jfile, 'utf8'));
                var olds = old && old.strings && old.strings.length ? old.strings : [];
                for (var oi = 0; oi < olds.length && MISSED_LIST.length < MISSED_MAX; oi++) {
                    if (typeof olds[oi] !== 'string') continue;
                    var okey = olds[oi].replace(/\d+/g, '0');
                    if (!MISSED[okey]) { MISSED[okey] = 1; MISSED_LIST.push(olds[oi]); }
                }
                JOURNAL = jfile;
                setInterval(function () { flushMissed(false); }, 8000);
                window.addEventListener('beforeunload', function () { flushMissed(true); });
            }
        } catch (e) {
            JOURNAL = null;
        }

        var drawHook = function (prev) {
            return function (text) {
                if (typeof text !== 'string' || BUSY) return prev.apply(this, arguments);
                var args = Array.prototype.slice.call(arguments);
                args[0] = tr(text);
                return prev.apply(this, args);
            };
        };
        if (typeof Bitmap !== 'undefined') {
            wrap(Bitmap.prototype, 'drawText', drawHook);
            wrap(Bitmap.prototype, 'measureTextWidth', drawHook);
        }

        if (typeof Window_Base !== 'undefined') {
            // текст с управляющими кодами: переводится целиком до разбора кодов
            wrap(Window_Base.prototype, 'convertEscapeCharacters', function (prev) {
                return function (text) {
                    if (typeof text !== 'string' || BUSY) return prev.apply(this, arguments);
                    var args = Array.prototype.slice.call(arguments);
                    try {
                        var t = tr(text);
                        if (!SHOW_ORIG && t.indexOf('\\') >= 0 && typeof $gameVariables !== 'undefined' && $gameVariables) {
                            // \V[n] со строкой, которую записал скрипт: строка тоже из словаря
                            t = t.replace(/\\V\[(\d+)\]/gi, function (all, n) {
                                var v = $gameVariables.value(parseInt(n, 10));
                                if (typeof v !== 'string') return all;
                                var x = tr(v);
                                return x === v ? all : x.replace(/\\/g, '\\\\');
                            });
                        }
                        args[0] = t;
                    } catch (e) {
                        args[0] = text;
                    }
                    return prev.apply(this, args);
                };
            });
            // посимвольный вывод уже переведённого текста: словарь здесь не нужен
            var busyHook = function (prev) {
                return function () {
                    BUSY++;
                    try { return prev.apply(this, arguments); } finally { BUSY--; }
                };
            };
            wrap(Window_Base.prototype, 'processCharacter', busyHook);
            wrap(Window_Base.prototype, 'flushTextState', busyHook);
            var nameHook = function (prev) {
                return function () {
                    var name = prev.apply(this, arguments);
                    try { return tr(name, true); } catch (e) { return name; }
                };
            };
            wrap(Window_Base.prototype, 'actorName', nameHook);
            wrap(Window_Base.prototype, 'partyMemberName', nameHook);
        }

        if (typeof Game_Message !== 'undefined') {
            // реплики, которые добавляет скрипт: $gameMessage.add("…")
            wrap(Game_Message.prototype, 'add', function (prev) {
                return function (text) {
                    if (typeof text !== 'string') return prev.apply(this, arguments);
                    var args = Array.prototype.slice.call(arguments);
                    try { args[0] = tr(text, true); } catch (e) { args[0] = text; }
                    return prev.apply(this, args);
                };
            });
        }

        // надписи плагинов, рисующих текст средствами PIXI, а не Bitmap
        try {
            if (typeof PIXI !== 'undefined' && PIXI.Text) {
                var pd = Object.getOwnPropertyDescriptor(PIXI.Text.prototype, 'text');
                if (pd && pd.get && pd.set && pd.configurable) {
                    Object.defineProperty(PIXI.Text.prototype, 'text', {
                        get: pd.get,
                        set: function (v) {
                            var out = v;
                            try { if (typeof v === 'string') out = tr(v); } catch (e) { out = v; }
                            pd.set.call(this, out);
                        },
                        enumerable: pd.enumerable,
                        configurable: true
                    });
                }
            }
        } catch (e) {
            // без PIXI.Text
        }
    }

    if (typeof Window_BattleLog !== 'undefined') {
        var _drawLineText = Window_BattleLog.prototype.drawLineText;
        Window_BattleLog.prototype.drawLineText = function (index) {
            this._rusFontSize = 0;
            try {
                var rect = this.lineRect ? this.lineRect(index) : this.itemRectForText(index);
                var text = plainText(this, this._lines[index]);
                var base = baseFontSize(this);
                var saved = this.contents.fontSize, size = base, min = Math.floor(base * MIN_SCALE);
                this.contents.fontSize = size;
                while (size > min && this.textWidth(text) > rect.width) {
                    size--;
                    this.contents.fontSize = size;
                }
                this.contents.fontSize = saved;
                if (size < base) this._rusFontSize = size;
            } catch (e) {
                this._rusFontSize = 0;
            }
            _drawLineText.call(this, index);
            this._rusFontSize = 0;
        };
    }
})();
