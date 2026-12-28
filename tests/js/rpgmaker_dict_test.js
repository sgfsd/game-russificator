// Проверка словаря показа Russificator.js вне игры: заглушки движка + временная папка с словарём.
var fs = require('fs'), path = require('path'), os = require('os');
var dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rus-js-'));
fs.mkdirSync(path.join(dir, 'js', 'plugins'), { recursive: true });
var dict = {
    version: 1,
    d: { 'Attack': 'Атака', 'Hello there': 'Привет', 'Old chest': 'Старый сундук', 'Sword': 'Меч',
         'Quest log': 'Журнал заданий', 'Line one': 'Строка один', '\\C[2]Warning\\C[0]': '\\C[2]Внимание\\C[0]' },
    t: [['You found %1 in the %2!', 'Вы нашли %1 в %2!'], ['Gold: %1', 'Золото: %1'], ['Level %1 (%2 exp)', 'Уровень %1 (%2 оп.)']]
};
fs.writeFileSync(path.join(dir, 'js', 'plugins', 'Russificator_dict.json'), JSON.stringify(dict));
fs.writeFileSync(path.join(dir, 'js', 'plugins', 'Russificator_missed.json'), JSON.stringify({ version: 1, strings: ['Earlier miss'] }));

var drawn = [];
global.window = { addEventListener: function () {}, location: { pathname: '/' } };
global.document = { addEventListener: function () {}, getElementById: function () { return null; } };
global.XMLHttpRequest = function () { this.open = function () {}; this.overrideMimeType = function () {}; this.send = function () {}; this.status = 404; };
global.Utils = { RPGMAKER_NAME: process.argv[2] || 'MZ' };
global.Bitmap = function () {};
Bitmap.prototype.drawText = function (text) { drawn.push(text); };
Bitmap.prototype.measureTextWidth = function (text) { return String(text).length * 10; };
global.Window_Base = function () {};
Window_Base.prototype.convertEscapeCharacters = function (text) {
    text = text.replace(/\\/g, '\x1b').replace(/\x1b\x1b/g, '\\');
    return text.replace(/\x1bV\[(\d+)\]/gi, function (a, n) { return $gameVariables.value(parseInt(n, 10)); });
};
Window_Base.prototype.processCharacter = function (ts) { this.contents.drawText(ts.text); };
Window_Base.prototype.processNormalCharacter = function () {};
Window_Base.prototype.flushTextState = function () {};
Window_Base.prototype.resetFontSettings = function () {};
Window_Base.prototype.actorName = function () { return 'Sword'; };
Window_Base.prototype.textWidth = function (t) { return 0; };
global.Game_Message = function () { this._texts = []; };
Game_Message.prototype.add = function (t) { this._texts.push(t); };
Game_Message.prototype.allText = function () { return this._texts.join('\n'); };
Game_Message.prototype.choices = function () { return []; };
global.$gameVariables = { value: function (n) { return n === 5 ? 'Old chest' : n === 6 ? 'C:\\dir' : 7; } };
global.PIXI = { Text: function () {} };
var pixiText = '';
Object.defineProperty(PIXI.Text.prototype, 'text', { get: function () { return pixiText; }, set: function (v) { pixiText = v; }, configurable: true, enumerable: true });
process.mainModule = { filename: path.join(dir, 'index.html') };
var timers = [];
global.setInterval = function (fn) { timers.push(fn); return 0; };

require(path.resolve(process.argv[3]));

var fails = 0;
function eq(got, want, what) {
    if (got !== want) { fails++; console.log('FAIL ' + what + ': ' + JSON.stringify(got) + ' != ' + JSON.stringify(want)); }
}
var b = new Bitmap(), w = new Window_Base();
w.contents = b;
function draw(s) { drawn = []; b.drawText(s, 0, 0, 100, 20); return drawn[0]; }

eq(draw('Attack'), 'Атака', 'exact');
eq(draw('  Attack '), '  Атака ', 'edges');
eq(draw('Attack:'), 'Атака:', 'tail marks');
eq(draw('Gold: 150'), 'Золото: 150', 'template number');
eq(draw('You found Sword in the Old chest!'), 'Вы нашли Меч в Старый сундук!', 'template sub-translation');
eq(draw('You found Меч in the cave!'), 'Вы нашли Меч в cave!', 'template with translated insert');
eq(draw('You found a rusty key in the cave!'), 'You found a rusty key in the cave!', 'template rejected: untranslated phrase insert');
eq(draw('Level 5 (120 exp)'), 'Уровень 5 (120 оп.)', 'template two holes');
eq(draw('Line one\nAttack'), 'Строка один\nАтака', 'per line');
eq(draw('Unknown text'), 'Unknown text', 'miss');
eq(draw(42), 42, 'non-string');
eq(draw('12:30'), '12:30', 'no letters');
eq(b.measureTextWidth('Attack'), 50, 'measure translated');
eq(w.convertEscapeCharacters('\\C[2]Warning\\C[0]'), '\x1bC[2]Внимание\x1bC[0]', 'escape text');
eq(w.convertEscapeCharacters('Take \\V[5] and \\V[7]'), 'Take Старый сундук and 7', 'string variable');
eq(w.convertEscapeCharacters('Path \\V[6]'), 'Path C:\\dir', 'string variable untouched');
drawn = []; w.processCharacter({ text: 'Attack' }); eq(drawn[0], 'Attack', 'busy: no lookup inside text state');
eq(w.actorName(1), 'Меч', 'actor name');
var gm = new Game_Message(); gm.add('Hello there'); gm.add('Never seen'); eq(gm.allText(), 'Привет\nNever seen', 'message add');
var pt = new PIXI.Text(); pt.text = 'Quest log'; eq(pt.text, 'Журнал заданий', 'pixi text');
draw('Time: 12:34'); draw('Time: 12:35'); draw('Привет, HP');
w.convertEscapeCharacters('Never seen');
timers.forEach(function (fn) { fn(); });
setTimeout(function () {
    var j = JSON.parse(fs.readFileSync(path.join(dir, 'js', 'plugins', 'Russificator_missed.json'), 'utf8'));
    eq(JSON.stringify(j.strings), JSON.stringify(['Earlier miss', 'You found a rusty key in the cave!', 'Unknown text', 'Take \\V[5] and \\V[7]', 'Path \\V[6]', 'C:\\dir', 'Time: 12:34', 'Never seen']), 'journal');
    console.log(fails ? fails + ' FAILED' : 'all ok (' + Utils.RPGMAKER_NAME + ')');
    process.exit(fails ? 1 : 0);
}, 300);
