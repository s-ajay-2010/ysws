"""Admin panel: a staff-only, server-rendered console in the site's own look.

Reads go straight to the models. State changes reuse what already exists:
orders are fulfilled and refunded through the shop API (``services`` writes the
ledger and the audit trail), and shop items are saved and deleted here with
their own audit row. Users are edited here too: profile fields save directly,
while role, ban and balance changes go through ``apps.accounts.roles`` and the
ledger so they keep their locks and audit rows. Reviews stay in Django's admin.
"""

from __future__ import annotations

import uuid
from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from apps.accounts.models import UserRole
from apps.accounts.roles import (
    ban_user,
    ensure_reviewers_left,
    set_reviewer,
    set_role,
    unban_user,
)
from apps.accounts.sessions import revoke_user_sessions
from apps.audit.models import AuditEvent
from apps.audit.services import (
    ACCOUNT_UPDATED,
    LEDGER_ADJUSTED,
    SHOP_ITEM_DELETED,
    SHOP_ITEM_SAVED,
    record_audit,
)
from apps.ledger.models import LedgerEntry
from apps.ledger.services import adjust, balance_for
from apps.program.conf import live
from apps.projects.models import Project, ProjectState
from apps.shop.models import Order, OrderState, ShopItem
from apps.shop.pricing import hours_for_price
from apps.web.panel_forms import ShopItemForm, UserPanelForm
from apps.web.views import _site_disabled

PAGE_SIZE = 25


def admin_required(view):
    """Signed in, enabled, and an admin (role or superuser); anyone else gets 403."""

    @wraps(view)
    @login_required
    def wrapper(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if (disabled := _site_disabled(request)) is not None:
            return disabled
        user = request.user
        if not (user.can_access and user.is_admin_role):
            raise PermissionDenied("Admin access is required.")
        return view(request, *args, **kwargs)

    return wrapper


@admin_required
def panel_home(request: HttpRequest) -> HttpResponse:
    User = get_user_model()
    projects = dict(Project.objects.values_list("state").annotate(n=Count("id")))
    orders = dict(Order.objects.values_list("state").annotate(n=Count("id")))
    context = {
        "user_count": User.objects.count(),
        "banned_count": User.objects.filter(is_banned=True).count(),
        "project_states": [
            (label, projects.get(value, 0)) for value, label in ProjectState.choices
        ],
        "order_states": [(label, orders.get(value, 0)) for value, label in OrderState.choices],
        "pending_orders": orders.get(OrderState.PENDING, 0),
        "currency_in_circulation": LedgerEntry.objects.aggregate(total=Sum("amount"))["total"] or 0,
        "low_stock": ShopItem.objects.filter(is_active=True, stock__lte=3).order_by("stock")[:5],
        "events": AuditEvent.objects.select_related("actor").order_by("-created_at")[:8],
    }
    return render(request, "web/panel_home.html", context)


@admin_required
def panel_orders(request: HttpRequest) -> HttpResponse:
    state = request.GET.get("state", "")
    query = request.GET.get("q", "").strip()
    orders = Order.objects.select_related("user", "item").order_by("-id")
    if state in OrderState.values:
        orders = orders.filter(state=state)
    else:
        state = ""
    if query:
        match = (
            Q(user__display_name__icontains=query)
            | Q(user__email__icontains=query)
            | Q(item__name__icontains=query)
            | Q(fulfilled_by_name__icontains=query)
        )
        # "8" or "#8" also finds order number 8.
        number = query.removeprefix("#").strip()
        if number.isdigit():
            match |= Q(pk=int(number))
        orders = orders.filter(match)
    paginator = Paginator(orders, PAGE_SIZE)
    page = paginator.get_page(request.GET.get("page"))
    context = {
        "page": page,
        "state": state,
        "q": query,
        "states": OrderState.choices,
        "total": paginator.count,
        "filtered": bool(state or query),
    }
    return render(request, "web/panel_orders.html", context)


def _delete_file_later(storage, name: str) -> None:
    """Remove a stored picture once the transaction that orphaned it commits."""
    if name:
        transaction.on_commit(lambda: storage.delete(name))


def _save_item(request: HttpRequest) -> None:
    item = None
    raw_id = request.POST.get("item_id", "").strip()
    if raw_id:
        item = get_object_or_404(ShopItem, pk=raw_id)
    old_image = item.image.name if item else ""
    form = ShopItemForm(request.POST, request.FILES, instance=item)
    if not form.is_valid():
        problems = "; ".join(
            f"{field}: {' '.join(errors)}" for field, errors in form.errors.items()
        )
        messages.error(request, f"Not saved. {problems}")
        return
    created = item is None
    changed = list(form.changed_data)
    with transaction.atomic():
        if item is not None:
            # Orders take stock under this row lock; an edit made from a stale
            # page must not overwrite what they took.
            current = ShopItem.objects.select_for_update().get(pk=item.pk).stock
            stock_was = request.POST.get("stock_was", "").strip()
            if stock_was.isdigit() and int(stock_was) != current and "stock" in changed:
                messages.error(
                    request,
                    f"Not saved: {item.name}'s stock changed to {current} while you were "
                    "editing. Reload and try again.",
                )
                return
            if "stock" not in changed:
                form.instance.stock = current
        saved = form.save(commit=False)
        saved.hours_equivalent = hours_for_price(saved.price)
        saved.save()
        record_audit(
            SHOP_ITEM_SAVED,
            actor=request.user,
            request=request,
            target=saved,
            metadata={"created": created, "changed": changed},
        )
        if old_image and saved.image.name != old_image:
            _delete_file_later(saved.image.storage, old_image)
    messages.success(request, f"{'Added' if created else 'Saved'} {saved.name}.")


def _delete_item(request: HttpRequest) -> None:
    item = get_object_or_404(ShopItem, pk=request.POST.get("item_id", "").strip() or 0)
    # Orders keep a protected link to their item (and its price history), so an
    # item that was ever bought is hidden instead of removed.
    if item.orders.exists():
        messages.error(
            request,
            f"{item.name} has orders, so it can't be deleted. Untick "
            '"Visible in shop" to hide it instead.',
        )
        return
    name, image = item.name, item.image
    with transaction.atomic():
        record_audit(
            SHOP_ITEM_DELETED,
            actor=request.user,
            request=request,
            target=item,
            metadata={"name": name, "price": item.price, "stock": item.stock},
        )
        item.delete()
        _delete_file_later(image.storage, image.name)
    messages.success(request, f"Deleted {name}.")


@admin_required
@require_http_methods(["GET", "POST"])
def panel_shop(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        if request.POST.get("action") == "delete":
            _delete_item(request)
        else:
            _save_item(request)
        return redirect("web:panel_shop")

    context = {
        "items": ShopItem.objects.annotate(order_count=Count("orders")).order_by(
            "-is_active", "price", "id"
        )
    }
    return render(request, "web/panel_shop.html", context)


class _Refused(Exception):
    """A user edit the panel will not make; the message is shown to the admin."""


def _form_problems(form) -> str:
    return "; ".join(
        f"{field.replace('_', ' ')}: {' '.join(errors)}" for field, errors in form.errors.items()
    )


def _save_user(request: HttpRequest) -> None:
    User = get_user_model()
    target = get_object_or_404(User, pk=request.POST.get("user_id", "").strip() or 0)
    actor = request.user
    form = UserPanelForm(request.POST, instance=target)
    if not form.is_valid():
        messages.error(request, f"{target} not saved. {_form_problems(form)}")
        return
    data = form.cleaned_data
    is_self = target.pk == actor.pk

    try:
        if target.is_superuser and not actor.is_superuser:
            raise _Refused("Only a superuser can edit a superuser.")
        if is_self and not data["is_active"]:
            raise _Refused("You can't disable your own account.")
        if is_self and data["is_banned"]:
            raise _Refused("You can't ban yourself.")
        if is_self and data["role"] != target.role:
            raise _Refused("You can't change your own role.")
        balance = data["balance"]
        if is_self and balance is not None and balance != data["balance_was"]:
            raise _Refused("You can't change your own balance; ask another admin.")
        # Django admin access: superusers only, and only when the box was moved,
        # so a role change (which sets is_staff itself) isn't undone by a stale tick.
        access = {
            flag: data[flag]
            for flag in ("is_staff", "is_superuser")
            if actor.is_superuser and data[flag] != getattr(target, flag)
        }
        if is_self and access:
            raise _Refused("You can't change your own Django admin access.")

        with transaction.atomic():
            locked = User.objects.select_for_update().get(pk=target.pk)
            changed = [f for f in form.changed_data if f in UserPanelForm.Meta.fields]
            # The reviewer floor, judged on the whole edit at once (role,
            # reviewer flag, enabled, superuser), not field by field.
            ensure_reviewers_left(
                locked,
                role=data["role"],
                is_reviewer=data["is_reviewer"],
                is_active=data["is_active"],
                is_superuser=access.get("is_superuser", locked.is_superuser),
            )
            if changed:
                # Only the edited columns: role and ban state are written below,
                # from the locked row, not from the copy read before the lock.
                form.save(commit=False).save(update_fields=changed)
                record_audit(
                    ACCOUNT_UPDATED,
                    actor=actor,
                    request=request,
                    target=locked,
                    metadata={"changed": changed, "via": "panel"},
                )
            if data["role"] != locked.role:
                set_role(
                    actor=actor,
                    target=locked,
                    role=data["role"],
                    reason="panel",
                    request=request,
                    floor_checked=True,
                )
            if data["is_reviewer"] != locked.is_reviewer:
                set_reviewer(
                    actor=actor,
                    target=locked,
                    is_reviewer=data["is_reviewer"],
                    reason="panel",
                    request=request,
                    floor_checked=True,
                )
            if access:
                User.objects.filter(pk=locked.pk).update(**access)
                record_audit(
                    ACCOUNT_UPDATED,
                    actor=actor,
                    request=request,
                    target=locked,
                    metadata={"changed": sorted(access), **access, "via": "panel"},
                )
            if "is_active" in changed and not data["is_active"]:
                # Disabling ends the account's sessions now, as a ban does,
                # rather than on their next request.
                transaction.on_commit(lambda: revoke_user_sessions(locked))
            if data["is_banned"] and not locked.is_banned:
                ban_user(actor=actor, target=locked, reason=data["banned_reason"], request=request)
            elif not data["is_banned"] and locked.is_banned:
                unban_user(actor=actor, target=locked, reason="panel", request=request)

            new_balance = data["balance"]
            if new_balance is not None and new_balance != data["balance_was"]:
                # The row lock above serialises this with orders, so the
                # balance read here is the one the adjustment is applied to.
                current = balance_for(locked)
                if current != data["balance_was"]:
                    raise _Refused(
                        f"The balance changed to {current} {live.PROGRAM.currency_symbol} "
                        "while you were editing. "
                        "Reload and try again."
                    )
                delta = new_balance - current
                if delta:
                    entry = adjust(
                        user=locked,
                        amount=delta,
                        reason=f"Admin: {data['balance_reason'].strip()}",
                        idempotency_key=f"adjust:{uuid.uuid4().hex}",
                    )
                    record_audit(
                        LEDGER_ADJUSTED,
                        actor=actor,
                        request=request,
                        target=locked,
                        metadata={
                            "entry": entry.pk,
                            "from": current,
                            "to": new_balance,
                            "amount": delta,
                            "reason": data["balance_reason"].strip(),
                        },
                    )
    except (_Refused, PermissionDenied, ValueError) as error:
        messages.error(request, f"{target} not saved. {error}")
        return
    messages.success(request, f"Saved {form.instance}.")


@admin_required
@require_http_methods(["GET", "POST"])
def panel_users(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        _save_user(request)
        # Back to the same search and page the edit was made from.
        keep = {k: v for k in ("q", "page") if (v := request.POST.get(f"back_{k}", "").strip())}
        url = reverse("web:panel_users")
        return redirect(f"{url}?{urlencode(keep)}" if keep else url)

    User = get_user_model()
    query = request.GET.get("q", "").strip()
    users = User.objects.annotate(balance=Coalesce(Sum("ledger_entries__amount"), 0)).order_by(
        "-id"
    )
    if query:
        users = users.filter(
            Q(display_name__icontains=query)
            | Q(email__icontains=query)
            | Q(hca_id__icontains=query)
            | Q(slack_id__icontains=query)
        )
    page = Paginator(users, PAGE_SIZE).get_page(request.GET.get("page"))
    context = {"page": page, "q": query, "roles": UserRole.choices}
    return render(request, "web/panel_users.html", context)
