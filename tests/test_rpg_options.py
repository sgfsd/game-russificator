"""Run the actual plugin with the two engine APIs. No game assets are required."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest


_JS = Path(__file__).resolve().parents[1] / "russificator/resources/rpgmaker/Russificator.js"


@pytest.mark.parametrize("engine", ["MV", "MZ"])
def test_options_boolean_display_is_scoped_and_switchable(engine):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed for the RPG Maker runtime check")
    harness = r"""
const fs = require('node:fs'), vm = require('node:vm');
const plugin = fs.readFileSync(process.argv[1], 'utf8');
const ctx = {
    Utils: { RPGMAKER_NAME: process.argv[2] },
    Window_Base: function () {}, Window_Options: function () {},
    document: { addEventListener(name, handler) { ctx[name] = handler; } }
};
ctx.Window_Options.prototype.booleanStatusText = function(value) {
    if (this.custom) return this.custom;
    return value ? 'ON' : 'OFF';
};
ctx.Window_Options.prototype.volumeStatusText = x => x + '%';
vm.runInNewContext(plugin,ctx);
const w = new ctx.Window_Options();
const toggle = () => ctx.keydown({altKey:true, keyCode:84, preventDefault(){}});
const results = [w.booleanStatusText(false),w.booleanStatusText(true), w.volumeStatusText(80)];
toggle();
results.push(w.booleanStatusText(false),w.booleanStatusText(true));
toggle();
results.push(w.booleanStatusText(true));
w.custom = 'Auto';
results.push(w.booleanStatusText(false));
w.custom = 'OFF';
results.push(w.booleanStatusText(true));
w.custom = 'オフ';
results.push(w.booleanStatusText(false));
vm.runInNewContext(plugin, {Window_Base:function(){}, Utils:ctx.Utils});
console.log(JSON.stringify(results));
"""
    output = subprocess.check_output(
        [node, "-e", harness, str(_JS), engine], encoding="utf-8", timeout=15
    )
    assert json.loads(output) == [
        "Выкл.", "Вкл.", "80%", "OFF", "ON", "Вкл.", "Auto", "OFF", "オフ",
    ]
