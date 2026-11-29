from .views import CommentDetailView, PostCommentListCreateView, PostLikeView, PostViewSet
from rest_framework.routers import DefaultRouter
from django.urls import include, path


router = DefaultRouter()
router.register("posts", PostViewSet, basename="post")

urlpatterns = [
    path("posts/<int:pk>/like/", PostLikeView.as_view(), name="post-like"),
    path("posts/<int:pk>/comments/", PostCommentListCreateView.as_view(), name="post-comments"),
    path("comments/<int:pk>/", CommentDetailView.as_view(), name="comment-detail"),
    path("", include(router.urls)),
]
