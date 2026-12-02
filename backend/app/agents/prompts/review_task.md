Review this pull request: {{ pr_url }}

{% if api_only -%}
- Repository: {{ owner }}/{{ repo }} (project `{{ project }}`, PR head `{{ head_sha[:12] }}`). **No local copy:**
  `read_file`, `list_files` and `git_log` fetch from GitHub at the PR head; `search_code` only does literal
  text search on the default branch. Read the files you need directly.
{% else -%}
- Repository: {{ owner }}/{{ repo }} (project `{{ project }}`, checked out at the PR head `{{ head_sha[:12] }}`)
{% endif -%}
- Title: {{ title }}
- Author: {{ author or "unknown" }}
- Branches: `{{ base_ref }}` ← `{{ head_ref }}`
{% if state != "open" %}- Note: this PR is **{{ state }}**.
{% endif %}
<pr_description>
{{ body or "(no description)" }}
</pr_description>

{% if linked_issues %}
## Linked issues

This PR is linked to the issue(s) below. Check whether the change actually resolves what each one
asks for, and point out anything it misses or gets wrong.
{% for i in linked_issues %}
<linked_issue ref="{{ i.ref }}" state="{{ i.state }}">
### {{ i.title }}

{{ i.body or "(no description)" }}{% if i.truncated %}
… (truncated){% endif %}
</linked_issue>
{% endfor %}
{% endif %}
## Changed files

{% for f in files -%}
- `{{ f.path }}` ({{ f.status }}{% if f.old_path %} from `{{ f.old_path }}`{% endif %}, +{{ f.additions }} -{{ f.deletions }}{% if f.is_binary %}, binary{% endif %}){% if f.excluded %} (generated/lockfile, skip unless relevant){% endif %}
{% endfor %}
{% if more_files %}- … and {{ more_files }} more files: call `list_changed_files` for the full list.
{% endif %}
{% if diff %}
## Annotated diff

{{ diff }}
{% else %}
The diff is too large to include ({{ diff_chars }} characters). Fetch it per file with
`get_pr_diff(pr_url, path=...)`, starting with the most important files.
{% endif %}
{% if instructions %}
## Extra instructions from the user

{{ instructions }}
{% endif %}
Investigate as needed with the tools, then call `submit_review`.
