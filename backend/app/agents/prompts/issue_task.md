Write a comment asking to be assigned to this issue: {{ issue_url }}

- Repository: {{ owner }}/{{ repo }} (project `{{ project }}`, default branch checked out)
- I am GitHub user `@{{ account or "me" }}`
- Title: {{ title }}
- Opened by: {{ author or "unknown" }}
- Labels: {{ labels | join(", ") if labels else "none" }}

<issue_body>
{{ body or "(empty)" }}
</issue_body>

## Discussion ({{ comments | length }} comment{{ "" if comments | length == 1 else "s" }})

{% for c in comments -%}
<comment author="{{ c.author }}" date="{{ c.date }}">
{{ c.body }}
</comment>
{% else -%}
(no comments yet)
{% endfor %}
## Pre-checks

- State: {{ prechecks.state }}
- Assignees: {{ prechecks.assignees | join(", ") if prechecks.assignees else "none" }}
- Others who asked to work on it: {{ prechecks.competing_requests | join("; ") if prechecks.competing_requests else "none" }}
- Open linked pull requests: {{ prechecks.linked_prs | join("; ") if prechecks.linked_prs else "none" }}
{% for w in prechecks.warnings %}- ⚠ {{ w }}
{% endfor %}
{% if instructions %}
## Extra instructions from the user

{{ instructions }}
{% endif %}
Read the guidelines and the relevant code, then call `submit_issue_comment`.
