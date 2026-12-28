"""Run the plugin's own dialog geometry code against independent UI hierarchies."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest


HARNESS = r"""
    class V {
        public float y;
        public V(float v) { y = v; }
    }
    class Box {
        public float height { get; set; }
    }
    class Ui {
        public Box rect { get; set; }
        public V anchorMin { get; set; }
        public V anchorMax { get; set; }
        public V pivot { get; set; }
        public V localScale { get; set; }
        public V anchoredPosition { get; set; }
        public Ui parent { get; set; }
        public bool enabled { get; set; }
        public bool isRootCanvas { get; set; }
        public string renderMode { get; set; }
        public string verticalFit { get; set; }
        public List<string> components = new List<string>();
        public Ui(Ui owner, float h, params string[] names) {
            rect = new Box {height=h};
            anchorMin = new V(.5f); anchorMax = new V(.5f); pivot = new V(.5f);
            localScale = new V(1); anchoredPosition = new V(0);
            parent = owner; enabled = isRootCanvas = true;
            renderMode = "ScreenSpaceOverlay"; verticalFit = "PreferredSize";
            components.AddRange(names);
        }
        public object GetComponent(string name) {
            return components.Contains(name) ? this : null;
        }
    }
    static void Expect(bool v, string name) {
        if (!v) throw new Exception("layout: "+name);
    }
    static bool Alive(object o) { return o != null; }

    class Label {
        public object font { get; set; }
    }
    class Font {
        public bool dynamic { get; set; }
    }
    static void Main() {
        Label sample = new Label();
        Expect(!UguiCanResize(sample), "missing font");
        sample.font = new Font { dynamic=false };
        Expect(!UguiCanResize(sample), "fixed bitmap");
        sample.font = new Font { dynamic=true };
        Expect(UguiCanResize(sample), "scalable font on the same widget");
        sample.font = new object();
        Expect(!UguiCanResize(sample), "unknown font capability");
        Ui canvas = new Ui(null, 900, "Canvas");
        Ui panel = new Ui(canvas, 840, "ContentSizeFitter", "VerticalLayoutGroup");
        Ui body = new Ui(panel, 740, "ContentSizeFitter");
        Expect(DialogSize(body, 20, 740)==0, "already fits");
        panel.localScale.y = 1.25f;
        float size = DialogSize(body, 20, 740);
        Expect(size>=15 && size<20 && (size/20*740+100)*1.25<=900, "scaled overflow");
        QueueDialogLayout(body);
        QueueDialogLayout(body);
        Expect(UnityEngine.UI.LayoutRebuilder.passes==0, "never rebuild during text setter");
        UpdateDialogLayouts();
        Expect(UnityEngine.UI.LayoutRebuilder.last==panel, "rebuild the affected parent");
        UpdateDialogLayouts();
        Expect(UnityEngine.UI.LayoutRebuilder.passes==1, "coalesce updates and drain");
        QueueDialogLayout(body);
        panel.components.Add("ScrollRect");
        UpdateDialogLayouts();
        Expect(UnityEngine.UI.LayoutRebuilder.passes==1, "ignore recycled or scrolling panel");
        panel.components.Remove("ScrollRect");
        panel.rect.height=170;
        Expect(DialogSize(body, 20, 740)<0, "parent not updated");
        panel.rect.height=840;
        foreach (string c in new string[]{"ScrollRect","RectMask2D","Mask"}) {
            panel.components.Add(c);
            Expect(DialogSize(body, 20, 740)==0, "scroll or clip "+c);
            panel.components.Remove(c);
        }
        body.components.Add("ScrollRect");
        Expect(DialogSize(body, 20, 740)==0, "scrolling text");
        body.components.Remove("ScrollRect");
        panel.anchorMin.y=0;
        Expect(DialogSize(body, 20, 740)==0, "stretched");
        panel.anchorMin.y=.5f;
        panel.pivot.y=1;
        Expect(DialogSize(body, 20, 740)==0, "non-centred pivot");
        panel.pivot.y=.5f;
        panel.verticalFit="Unconstrained";
        Expect(DialogSize(body, 20, 740)==0, "fixed height");
        panel.verticalFit="PreferredSize";
        canvas.renderMode="WorldSpace";
        Expect(DialogSize(body, 20, 740)==0, "world");
        canvas.renderMode="ScreenSpaceCamera";
        Expect(DialogSize(body, 20, 740)>0, "camera");
        canvas.isRootCanvas=false;
        Expect(DialogSize(body, 20, 740)==0, "nested");
        canvas.isRootCanvas=true;
        panel.anchoredPosition.y=400;
        Expect(DialogSize(body, 20, 740)==0, "displaced");
        panel.anchoredPosition.y=0;
        panel.localScale.y=0;
        Expect(DialogSize(body, 20, 740)==0, "hidden");
        Expect(DialogSize(new object(), 20, 740)==0, "unsupported");
        Expect(DialogSize(null, 20, 740)==0, "destroyed");
        panel.localScale.y=1;
        panel.rect.height=1340;
        body.rect.height=1240;
        Expect(DialogSize(body, 20, 1240)==0, "unreadable reduction");
        Expect(DialogSize(body, 20, Single.NaN)==0, "invalid number");
    }
"""


def test_dialog_bounds(tmp_path):
    path = Path(__file__).resolve().parents[1] / "russificator/resources/unity/RussificatorUnity.cs"
    code = path.read_text(encoding="utf-8-sig")
    marker = "#region AutoHeightDialog"
    assert marker in code, "missing parent canvas bounds check"
    logic = code.split(marker, 1)[1].split("#endregion", 1)[0]
    check = code.split("static void Check(object inst)", 1)[1]
    assert check.index("!tmp && !UguiCanResize(inst)") < check.index("KeepOneLine(inst,")
    harness = tmp_path / "Test.cs"
    harness.write_text("using System; using System.Reflection; using System.Collections.Generic;\n"
                       "class Probe {\n" + logic + HARNESS + "}\n", encoding="utf-8-sig")
    with harness.open("a", encoding="utf-8") as out:
        out.write("""
namespace UnityEngine.UI {
    class LayoutRebuilder {
        public static object last;
        public static int passes;
        public static void ForceRebuildLayoutImmediate(object panel) { last=panel; ++passes; }
    }
}
""")
    exe = tmp_path / "Test.exe"
    if os.name == "nt":
        compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        command = [str(exe)]
    else:
        compiler = Path(shutil.which("mcs") or "missing")
        command = ["mono", str(exe)]
    if not compiler.is_file() or (os.name != "nt" and not shutil.which("mono")):
        pytest.skip("C# compiler and Mono/.NET Framework required")
    subprocess.run([str(compiler), "-nologo", "-out:" + str(exe), str(harness)], check=True, timeout=30)
    subprocess.run(command, check=True, timeout=15)
