from app.core.diff_parser import is_excluded, parse_diff
from app.core.models import DEFAULT_DIFF_EXCLUDE_GLOBS

DIFF = """\
diff --git a/src/app.py b/src/app.py
index 1111111..2222222 100644
--- a/src/app.py
+++ b/src/app.py
@@ -1,4 +1,5 @@
 import os
-import sys
+import sys, json
+import re

 def a():
@@ -20,3 +21,3 @@ def b():
     x = 1
-    y = 2
+    y = 3
     return x
diff --git a/bin.dat b/bin.dat
index bdc955b..8835708 100644
Binary files a/bin.dat and b/bin.dat differ
diff --git a/del.txt b/del.txt
deleted file mode 100644
index 286c5f5..0000000
--- a/del.txt
+++ /dev/null
@@ -1 +0,0 @@
-gone
diff --git a/old.txt b/new.txt
similarity index 100%
rename from old.txt
rename to new.txt
diff --git a/sp ace.txt b/sp ace.txt
new file mode 100644
index 0000000..45b983b
--- /dev/null
+++ b/sp ace.txt
@@ -0,0 +1,2 @@
+hi
+there
\\ No newline at end of file
diff --git a/yarn.lock b/yarn.lock
index 1..2 100644
--- a/yarn.lock
+++ b/yarn.lock
@@ -1 +1 @@
-a
+b
"""


def test_file_metadata() -> None:
    parsed = parse_diff(DIFF)
    summary = {f.path: (f.status, f.additions, f.deletions, f.is_binary) for f in parsed.files}
    assert summary == {
        "src/app.py": ("modified", 3, 2, False),
        "bin.dat": ("modified", 0, 0, True),
        "del.txt": ("deleted", 0, 1, False),
        "new.txt": ("renamed", 0, 0, False),
        "sp ace.txt": ("added", 2, 0, False),
        "yarn.lock": ("modified", 1, 1, False),
    }
    assert parsed.get("new.txt").old_path == "old.txt"


def test_valid_anchor_sets() -> None:
    f = parse_diff(DIFF).get("src/app.py")
    assert f.valid_lines("RIGHT") == [1, 2, 3, 4, 5, 21, 22, 23]
    assert f.valid_lines("LEFT") == [1, 2, 3, 4, 20, 21, 22]
    assert parse_diff(DIFF).get("del.txt").valid_lines("LEFT") == [1]
    assert parse_diff(DIFF).get("sp ace.txt").valid_lines("RIGHT") == [1, 2]


def test_validate_anchor() -> None:
    d = parse_diff(DIFF)
    assert d.validate_anchor("src/app.py", 3) is None
    assert d.validate_anchor("src/app.py", 2, "LEFT") is None
    assert d.validate_anchor("src/app.py", 20, "LEFT") is None  # context line, old side
    assert d.validate_anchor("del.txt", 1, "LEFT") is None
    assert "not in the diff" in d.validate_anchor("src/app.py", 10)
    assert "not in the diff" in d.validate_anchor("del.txt", 1, "RIGHT")
    assert "not part of this diff" in d.validate_anchor("missing.py", 1)
    assert "binary" in d.validate_anchor("bin.dat", 1)


def test_validate_ranges() -> None:
    d = parse_diff(DIFF)
    assert d.validate_anchor("src/app.py", 3, start_line=1) is None
    assert d.validate_anchor("src/app.py", 3, "RIGHT", start_line=2, start_side="LEFT") is None
    assert "same diff hunk" in d.validate_anchor("src/app.py", 21, start_line=3)
    assert "less than" in d.validate_anchor("src/app.py", 3, start_line=3)
    assert "start_line" in d.validate_anchor("src/app.py", 3, start_line=0)


def test_nearest_lines() -> None:
    d = parse_diff(DIFF)
    assert d.nearest_lines("src/app.py", 10) == [3, 4, 5]
    assert d.nearest_lines("src/app.py", 19, k=2) == [21, 22]
    assert d.nearest_lines("missing", 1) == []


def test_annotated_output() -> None:
    d = parse_diff(DIFF)
    text = d.annotated("src/app.py")
    lines = text.splitlines()
    assert lines[0] == "### src/app.py (modified, +3 -2)"
    assert lines[1] == "@@ -1,4 +1,5 @@"
    assert "     1     1    import os" in lines
    assert "     2         -import sys" in lines
    assert "           3   +import re" in lines
    assert any(line.startswith("@@ -20,3 +21,3 @@ def b():") for line in lines)

    assert "binary)" in d.annotated("bin.dat")
    assert "renamed without content changes" in d.annotated("new.txt")
    assert "No newline" not in d.annotated("sp ace.txt")


def test_excludes() -> None:
    d = parse_diff(DIFF, DEFAULT_DIFF_EXCLUDE_GLOBS)
    assert [f.path for f in d.files if f.excluded] == ["yarn.lock"]
    assert "yarn.lock" not in d.annotated()
    assert "yarn.lock" in d.annotated(include_excluded=True)
    assert d.annotated_size() == sum(len(f.annotated) for f in d.included_files)

    globs = DEFAULT_DIFF_EXCLUDE_GLOBS
    assert is_excluded("web/package-lock.json", globs)
    assert is_excluded("dist/a/b.js", globs)
    assert is_excluded("static/app.min.js", globs)
    assert not is_excluded("src/dist.py", globs)


def test_empty_diff() -> None:
    assert parse_diff("").files == []


def test_snippet_context_and_ranges() -> None:
    f = parse_diff(DIFF).get("src/app.py")
    one = f.snippet(3)  # "+import re" (new line 3)
    assert [(d.kind, d.old, d.new) for d in one] == [
        (" ", 1, 1),
        ("-", 2, None),
        ("+", None, 2),
        ("+", None, 3),
        (" ", 3, 4),
    ]
    removed = f.snippet(2, "LEFT")
    assert removed[-2].kind == "-" and removed[-2].old == 2
    rng = f.snippet(3, start_line=2)
    assert rng[0].new == 1 and rng[-1].new == 4
    second = f.snippet(22)  # stays inside hunk 2
    assert {d.hunk for d in second} == {1}
    assert f.snippet(10) == []
