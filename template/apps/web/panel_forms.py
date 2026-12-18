"""Forms for the admin panel."""

from __future__ import annotations

from django import forms

from apps.accounts.models import User, UserRole
from apps.common.images import check_image_upload
from apps.shop.models import ShopItem


class ShopItemForm(forms.ModelForm):
    """Name, blurb, price, stock, picture and visibility of a shop item.

    ``hours_equivalent`` is not asked for: the view derives it from the price and
    ``CURRENCY_PER_HOUR`` so the two can never drift apart.
    """

    class Meta:
        model = ShopItem
        fields = ("name", "description", "price", "stock", "image", "is_active")

    def clean_image(self):
        image = self.cleaned_data.get("image")
        # Unchanged (existing file or nothing) or cleared: nothing to check.
        if not image or not hasattr(image, "content_type"):
            return image
        return check_image_upload(image, stem="item")


class UserPanelForm(forms.ModelForm):
    """Everything an admin may change about an account from the panel.

    Profile, verification and address fields save straight onto the row (Hack
    Club Auth overwrites the ones it owns at the person's next sign-in). Role,
    ban, balance and Django admin access are only
    read here: the view applies them through ``apps.accounts.roles`` and the
    ledger so they keep their locks and audit rows.
    """

    role = forms.ChoiceField(choices=UserRole.choices)
    is_reviewer = forms.BooleanField(required=False)
    is_banned = forms.BooleanField(required=False)
    banned_reason = forms.CharField(max_length=300, required=False)
    balance = forms.IntegerField(required=False)
    balance_was = forms.IntegerField(required=False, widget=forms.HiddenInput)
    balance_reason = forms.CharField(max_length=150, required=False)
    # Django admin access. Only a superuser's edits apply these (see the view),
    # so they are plain fields rather than model fields an admin could post.
    is_staff = forms.BooleanField(required=False)
    is_superuser = forms.BooleanField(required=False)

    class Meta:
        model = User
        fields = (
            "display_name",
            "email",
            "slack_id",
            "verification_status",
            "is_eligible",
            "is_active",
            "address_street",
            "address_city",
            "address_region",
            "address_postal_code",
            "address_country",
        )

    def clean_slack_id(self):
        # Blank must be NULL, or a second account without one breaks the unique index.
        return (self.cleaned_data.get("slack_id") or "").strip() or None

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("is_banned") and not (cleaned.get("banned_reason") or "").strip():
            self.add_error("banned_reason", "A ban needs a reason.")
        balance = cleaned.get("balance")
        if balance is not None and balance != cleaned.get("balance_was"):
            if not (cleaned.get("balance_reason") or "").strip():
                self.add_error("balance_reason", "Say why the balance is changing.")
        return cleaned
