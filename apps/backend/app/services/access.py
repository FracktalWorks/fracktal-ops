"""
access.py -- the permission rules, in one place.

Route files used to each carry their own copy of "is this caller staff?"
and "may this caller see this project / order?", and the copies drifted
apart (#596): support requests let any role in as a project's owner, while
/api/projects only ever let a *customer* in that way. Every rule here is the
one the strictest existing copy enforced; callers raise exactly what they
raised before.

Not yet adopted everywhere: customer.py, quotes.py, projects.py and auth.py
still hold their own copies while open PRs edit those files. Move them here
when those land, rather than adding another copy.

A caller ("user") is the dict get_current_user / get_current_user_optional
return, or None for an anonymous request. Objects with the same attributes
are accepted too, so tests and services can pass a Prisma row.
"""

from typing import Any, Optional

from fastapi import HTTPException, Request, status

STAFF_ROLES = frozenset({"admin", "internal"})


def _field(obj: Any, name: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def is_staff(user: Optional[Any]) -> bool:
    """True only for an authenticated internal or admin caller.

    Anonymous (None), a customer, and any other role (such as the legacy
    "user") are not staff.
    """
    if not user:
        return False
    return _field(user, "role") in STAFF_ROLES


def assert_project_access(
    project: Any,
    request: Request,
    user: Optional[Any],
    *,
    not_found_detail: Optional[str] = None,
) -> None:
    """Raise a 404 unless the caller may use this project.

    Allowed, in order:
      1. staff (admin or internal);
      2. a caller whose role is "customer" and whose id is the project's
         userId -- no other role counts as the owner;
      3. a request carrying a valid X-Project-Token for this project (guest
         access, #302).

    Anything else gets a 404, never a 403, so a probe can't learn the project
    exists. not_found_detail is the 404's message; by default it is the one
    /api/projects uses.
    """
    # Imported here: projects.py owns the token format, and importing it at
    # module level would tie every importer of this module to that router.
    from app.api.routes.projects import PROJECT_TOKEN_HEADER, _project_token_matches

    if is_staff(user):
        return
    project_user_id = _field(project, "userId")
    if (
        _field(user, "role") == "customer"
        and project_user_id
        and project_user_id == _field(user, "id")
    ):
        return
    project_id = _field(project, "id")
    if _project_token_matches(request.headers.get(PROJECT_TOKEN_HEADER), str(project_id)):
        return
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=not_found_detail
        if not_found_detail is not None
        else f"Project with id '{project_id}' not found.",
    )


def assert_order_access(
    order: Any,
    user: Optional[Any],
    *,
    detail: str = "You do not have permission to access this order.",
) -> None:
    """Raise a 403 unless the caller may act on this order.

    - A guest order (no userId) is reachable by anyone holding its id.
    - An order linked to a user is open to staff and to the caller whose id
      is the order's userId, whatever that caller's role.
    - Everyone else, an anonymous caller included, gets 403 with `detail`.
      There is no 401 for the anonymous case.

    The caller must have found the order already (a missing order is the
    caller's own 404).
    """
    owner_id = _field(order, "userId")
    if not owner_id:
        return
    if is_staff(user):
        return
    if user and _field(user, "id") == owner_id:
        return
    raise HTTPException(status.HTTP_403_FORBIDDEN, detail)
