"""Parse unified diffs into per-file structures for the agent and for GitHub.

Two jobs:

1. **Anchor validation.** GitHub only accepts inline review comments on lines that
   appear in the diff: ``side=RIGHT`` for added/context lines (new line numbers),
   ``side=LEFT`` for removed/context lines (old line numbers). A multi-line range
   must stay inside one hunk. One invalid anchor makes GitHub reject the whole
   review (422), so every comment is checked here first.

2. **Annotated diff.** Each line is prefixed with its old/new line numbers so the
   agent can anchor comments exactly::

       @@ -10,4 +10,5 @@ def handler
          10    10   unchanged
          11         -removed
                11   +added
"""

from dataclasses import dataclass, field
from fnmatch import fnmatch
from typing import Literal

from unidiff import PatchSet

Side = Literal["LEFT", "RIGHT"]
FileStatus = Literal["added", "deleted", "modified", "renamed"]


@dataclass(frozen=True)
class DiffLine:
    hunk: int
    kind: Literal["+", "-", " "]
    old: int | None
    new: int | None
    text: str


@dataclass
class FileDiff:
    path: str
    old_path: str | None
    status: FileStatus
    additions: int
    deletions: int
    is_binary: bool
    patch: str  # this file's raw diff text
    annotated: str
    # (side, line) -> hunk index; used to validate anchors and ranges
    anchors: dict[tuple[Side, int], int] = field(default_factory=dict)
    lines: list[DiffLine] = field(default_factory=list)
    excluded: bool = False

    def valid_lines(self, side: Side) -> list[int]:
        return sorted(line for s, line in self.anchors if s == side)

    def _index(self, side: Side, line: int) -> int | None:
        attr = "new" if side == "RIGHT" else "old"
        for i, dl in enumerate(self.lines):
            # a removed line has no new number and an added line no old number
            if getattr(dl, attr) == line and (dl.kind != ("-" if side == "RIGHT" else "+")):
                return i
        return None

    def snippet(
        self,
        line: int,
        side: Side = "RIGHT",
        start_line: int | None = None,
        start_side: Side | None = None,
        context: int = 3,
    ) -> list[DiffLine]:
        """The diff lines a comment points at, plus a little context from its hunk."""
        end = self._index(side, line)
        if end is None:
            return []
        start = self._index(start_side or side, start_line) if start_line is not None else end
        start = end if start is None or start > end else start
        hunk = self.lines[end].hunk
        lo = start
        while lo > 0 and start - lo < context and self.lines[lo - 1].hunk == hunk:
            lo -= 1
        hi = end
        while hi + 1 < len(self.lines) and hi - end < 1 and self.lines[hi + 1].hunk == hunk:
            hi += 1
        return self.lines[lo : hi + 1]


@dataclass
class ParsedDiff:
    files: list[FileDiff]

    def get(self, path: str) -> FileDiff | None:
        return next((f for f in self.files if f.path == path), None)

    @property
    def included_files(self) -> list[FileDiff]:
        return [f for f in self.files if not f.excluded]

    def annotated(self, path: str | None = None, include_excluded: bool = False) -> str:
        files = [self.get(path)] if path else self.files
        parts = [
            f.annotated for f in files if f is not None and (include_excluded or not f.excluded)
        ]
        return "\n".join(parts)

    def annotated_size(self) -> int:
        return sum(len(f.annotated) for f in self.included_files)

    def apply_excludes(self, globs: list[str]) -> None:
        for f in self.files:
            f.excluded = is_excluded(f.path, globs)

    def validate_anchor(
        self,
        path: str,
        line: int,
        side: Side = "RIGHT",
        start_line: int | None = None,
        start_side: Side | None = None,
    ) -> str | None:
        """Return ``None`` when the anchor is valid, else a human-readable reason."""
        f = self.get(path)
        if f is None:
            return f"{path!r} is not part of this diff"
        if f.is_binary:
            return f"{path!r} is a binary file"
        hunk = f.anchors.get((side, line))
        if hunk is None:
            return f"{side} line {line} of {path!r} is not in the diff"
        if start_line is not None:
            s_side = start_side or side
            s_hunk = f.anchors.get((s_side, start_line))
            if s_hunk is None:
                return f"{s_side} start_line {start_line} of {path!r} is not in the diff"
            if s_hunk != hunk:
                return "start_line and line must be in the same diff hunk"
            if s_side == side and start_line >= line:
                return "start_line must be less than line"
        return None

    def nearest_lines(self, path: str, line: int, side: Side = "RIGHT", k: int = 3) -> list[int]:
        f = self.get(path)
        if f is None:
            return []
        return sorted(sorted(f.valid_lines(side), key=lambda n: (abs(n - line), n))[:k])


def is_excluded(path: str, globs: list[str]) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch(path, g) or fnmatch(name, g) for g in globs)


def _strip_prefix(p: str | None) -> str | None:
    if p is None or p == "/dev/null":
        return None
    return p[2:] if p.startswith(("a/", "b/")) else p


def parse_diff(diff_text: str, exclude_globs: list[str] | None = None) -> ParsedDiff:
    files: list[FileDiff] = []
    for pf in PatchSet(diff_text):
        source = _strip_prefix(pf.source_file)
        if pf.is_added_file:
            status: FileStatus = "added"
        elif pf.is_removed_file:
            status = "deleted"
        elif pf.is_rename:
            status = "renamed"
        else:
            status = "modified"
        path = pf.path
        old_path = source if status == "renamed" else None

        stats = f"+{pf.added} -{pf.removed}"
        header = f"### {path} ({status}"
        header += f" from {old_path}" if old_path else ""
        header += ", binary)" if pf.is_binary_file else f", {stats})"
        out = [header]
        anchors: dict[tuple[Side, int], int] = {}
        lines: list[DiffLine] = []

        for h_idx, hunk in enumerate(pf):
            section = f" {hunk.section_header}" if hunk.section_header else ""
            out.append(
                f"@@ -{hunk.source_start},{hunk.source_length} "
                f"+{hunk.target_start},{hunk.target_length} @@{section}"
            )
            for ln in hunk:
                old = ln.source_line_no
                new = ln.target_line_no
                if ln.is_added or ln.is_context:
                    anchors[("RIGHT", new)] = h_idx
                if ln.is_removed or ln.is_context:
                    anchors[("LEFT", old)] = h_idx
                if ln.line_type not in ("+", "-", " "):
                    continue  # "\ No newline at end of file"
                lines.append(DiffLine(h_idx, ln.line_type, old, new, ln.value.rstrip("\n")))
                left = f"{old:>6}" if old is not None else " " * 6
                right = f"{new:>6}" if new is not None else " " * 6
                out.append(f"{left}{right}   {ln.line_type}{ln.value.rstrip(chr(10))}")

        if pf.is_rename and not len(pf):
            out.append("(renamed without content changes)")

        files.append(
            FileDiff(
                path=path,
                old_path=old_path,
                status=status,
                additions=pf.added,
                deletions=pf.removed,
                is_binary=pf.is_binary_file,
                patch=str(pf),
                annotated="\n".join(out) + "\n",
                anchors=anchors,
                lines=lines,
            )
        )

    parsed = ParsedDiff(files)
    if exclude_globs:
        parsed.apply_excludes(exclude_globs)
    return parsed
