from rest_framework.permissions import BasePermission, SAFE_METHODS
from accounts.models import CustomUser


class CanCreateBlogOrReadOnly(BasePermission):
    message = "Only users with the author role can create or modify blog posts."

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and (user.is_superuser or getattr(user, "role", None) == CustomUser.Role.AUTHOR)
        )


class IsOwnerOrReadOnly(BasePermission):
    message = "You do not have permission to modify or delete this resource."

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return obj.author == request.user
