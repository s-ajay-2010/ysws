"""Forms for the server-rendered user site.

Forms only collect the fields Ari needs; every state change still runs through
the services (``apps.reviews.services.submit_project`` for shipping).
"""

from __future__ import annotations

from urllib.parse import urlparse

from django import forms

from apps.integrations.github import GitHubError, parse_repo_url
from apps.projects.models import Project


class ProjectShipForm(forms.ModelForm):
    """Step 1 of shipping: the details a project needs before it can be reviewed.

    The URL fields are declared explicitly (rather than generated from the
    model) so they pin ``assume_scheme="https"``; otherwise Django's pending
    default change warns on every use.
    """

    repo_url = forms.URLField(
        label="Repository URL",
        max_length=500,
        assume_scheme="https",
        help_text="A public repository Ari's reviewers can open.",
        widget=forms.URLInput(attrs={"placeholder": "https://github.com/you/project"}),
    )
    demo_url = forms.URLField(
        label="Demo or video URL",
        max_length=500,
        assume_scheme="https",
        help_text="A live demo or a short video of the project working.",
        widget=forms.URLInput(attrs={"placeholder": "https://your-demo.example"}),
    )
    hackatime_projects = forms.MultipleChoiceField(
        label="Hackatime projects",
        help_text="Pick every Hackatime project you worked on this in. Each one can belong "
        "to only one of your projects.",
        error_messages={"required": "Pick at least one Hackatime project."},
    )

    class Meta:
        model = Project
        fields = ("repo_url", "demo_url")

    def __init__(self, *args, hackatime_choices: list[str], taken: set[str], **kwargs):
        """``hackatime_choices`` are the names that may be picked; ``taken`` ones are
        already linked to another of the owner's projects and are refused."""
        super().__init__(*args, **kwargs)
        self.taken = taken
        field = self.fields["hackatime_projects"]
        field.choices = [(name, name) for name in hackatime_choices]
        if self.instance.pk and not self.is_bound:
            field.initial = list(self.instance.hackatime_links.values_list("name", flat=True))

    def clean_repo_url(self):
        """Same rule as the API: a github.com repository, stored canonically."""
        try:
            ref = parse_repo_url(self.cleaned_data["repo_url"])
        except GitHubError as exc:
            raise forms.ValidationError(exc.message) from exc
        return f"https://github.com/{ref.slug}"

    def clean_demo_url(self):
        """Same rule as the API: http or https only (Django's URLField also allows ftp)."""
        value = self.cleaned_data["demo_url"].strip()
        if urlparse(value).scheme not in ("http", "https"):
            raise forms.ValidationError("Demo URL must be an http or https link.")
        return value

    def clean_hackatime_projects(self):
        names = self.cleaned_data["hackatime_projects"]
        clash = sorted(set(names) & self.taken)
        if clash:
            raise forms.ValidationError(f'"{clash[0]}" is already linked to another project.')
        return names
