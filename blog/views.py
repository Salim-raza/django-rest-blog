from django.db import IntegrityError
from django.db.models import BooleanField, Count, Exists, OuterRef, Value
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from drf_yasg.utils import swagger_auto_schema
from rest_framework import generics, status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Comment, Like, Post
from .pagination import CustomPagination
from .permissions import CanCreateBlogOrReadOnly, IsOwnerOrReadOnly
from .serializers import (
    CommentSerializer,
    CommentWriteSerializer,
    PostSerializer,
    PostWriteSerializer,
)


class ResponseSerializerMixin:
    response_serializer_class = None
    
    def _serialize_response(self, instance, status_code, headers=None):
        response_serializer = self.response_serializer_class(
            instance,
            context=self.get_serializer_context(),
        )
        return Response(response_serializer.data, status=status_code, headers=headers)


@method_decorator(
    name="list",
    decorator=swagger_auto_schema(
        tags=["Posts"],
        operation_summary="List All Posts",
        operation_description="Retrieve all blog posts created by any user.",
    ),
)
@method_decorator(
    name="create",
    decorator=swagger_auto_schema(
        tags=["Posts"],
        operation_summary="Create a Post",
        operation_description=(
            "Create a new blog post using only title and content. "
            "Requires the author role; the authenticated user is automatically assigned as the author."
        ),
        request_body=PostWriteSerializer,
        responses={201: PostSerializer},
    ),
)
@method_decorator(
    name="retrieve",
    decorator=swagger_auto_schema(
        tags=["Posts"],
        operation_summary="Retrieve a Post",
        operation_description="Retrieve details of a specific blog post by ID.",
    ),
)
@method_decorator(
    name="update",
    decorator=swagger_auto_schema(
        tags=["Posts"],
        operation_summary="Update a Post (Full)",
        operation_description="Fully update an existing blog post. Only the post owner can update it.",
        request_body=PostWriteSerializer,
        responses={200: PostSerializer},
    ),
)
@method_decorator(
    name="partial_update",
    decorator=swagger_auto_schema(
        tags=["Posts"],
        operation_summary="Update a Post (Partial)",
        operation_description="Partially update an existing blog post. Only the post owner can update it.",
        request_body=PostWriteSerializer,
        responses={200: PostSerializer},
    ),
)
@method_decorator(
    name="destroy",
    decorator=swagger_auto_schema(
        tags=["Posts"],
        operation_summary="Delete a Post",
        operation_description="Delete an existing blog post. Only the post owner can delete it.",
    ),
)
class PostViewSet(ResponseSerializerMixin, viewsets.ModelViewSet):
    serializer_class = PostSerializer
    response_serializer_class = PostSerializer
    permission_classes = [IsAuthenticated, CanCreateBlogOrReadOnly, IsOwnerOrReadOnly]
    pagination_class = CustomPagination

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return PostWriteSerializer
        return PostSerializer

    def get_queryset(self):
        queryset = Post.objects.select_related("author").annotate(
            _likes_count=Count("likes", distinct=True),
            _comments_count=Count("comments", distinct=True),
        )
        user = getattr(self.request, "user", None)
        if user and user.is_authenticated:
            queryset = queryset.annotate(
                _is_liked=Exists(Like.objects.filter(post=OuterRef("pk"), user=user))
            )
        else:
            queryset = queryset.annotate(
                _is_liked=Value(False, output_field=BooleanField())
            )
        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Attach the authenticated user from JWT auth as author; ignore any client-sent author/userId.
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        return self._serialize_response(serializer.instance, status.HTTP_201_CREATED, headers=headers)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return self._serialize_response(serializer.instance, status.HTTP_200_OK)

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)


class PostLikeView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=["Likes"],
        operation_summary="Like a Post",
        operation_description="Like a blog post. Duplicate likes by the same user are prevented.",
        responses={
            201: "Post liked successfully.",
            400: "You have already liked this post.",
            404: "Post not found.",
        },
    )
    def post(self, request, pk):
        post = get_object_or_404(Post, pk=pk)
        try:
            _, created = Like.objects.get_or_create(user=request.user, post=post)
        except IntegrityError:
            created = False

        if not created:
            return Response(
                {"detail": "You have already liked this post."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {
                "detail": "Post liked successfully.",
                "likes_count": post.likes.count(),
            },
            status=status.HTTP_201_CREATED,
        )

    @swagger_auto_schema(
        tags=["Likes"],
        operation_summary="Unlike a Post",
        operation_description="Remove the authenticated user's like from a blog post.",
        responses={
            200: "Post unliked successfully.",
            404: "Post or like not found.",
        },
    )
    def delete(self, request, pk):
        post = get_object_or_404(Post, pk=pk)
        deleted_count, _ = Like.objects.filter(user=request.user, post=post).delete()
        if deleted_count == 0:
            return Response(
                {"detail": "You have not liked this post."},
                status=status.HTTP_404_NOT_FOUND,
            )

        return Response(
            {
                "detail": "Post unliked successfully.",
                "likes_count": post.likes.count(),
            },
            status=status.HTTP_200_OK,
        )


@method_decorator(
    name="get",
    decorator=swagger_auto_schema(
        tags=["Comments"],
        operation_summary="List Post Comments",
        operation_description="Retrieve all comments on a specific blog post.",
    ),
)
@method_decorator(
    name="post",
    decorator=swagger_auto_schema(
        tags=["Comments"],
        operation_summary="Add a Comment",
        operation_description=(
            "Add a new comment to a blog post using only content. "
            "Any logged-in user can comment; the authenticated user is automatically assigned as the author."
        ),
        request_body=CommentWriteSerializer,
        responses={201: CommentSerializer},
    ),
)
class PostCommentListCreateView(ResponseSerializerMixin, generics.ListCreateAPIView):
    serializer_class = CommentSerializer
    response_serializer_class = CommentSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    def get_serializer_class(self):
        request = getattr(self, "request", None)
        if request and request.method == "POST":
            return CommentWriteSerializer
        return CommentSerializer

    def get_post(self):
        return get_object_or_404(Post, pk=self.kwargs["pk"])

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Comment.objects.none()
        post = self.get_post()
        return Comment.objects.filter(post=post).select_related("author", "post")

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Attach the authenticated user from JWT auth as comment author; ignore any client-sent author/userId.
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        return self._serialize_response(serializer.instance, status.HTTP_201_CREATED, headers=headers)

    def perform_create(self, serializer):
        post = self.get_post()
        serializer.save(post=post, author=self.request.user)


@method_decorator(
    name="get",
    decorator=swagger_auto_schema(
        tags=["Comments"],
        operation_summary="Retrieve a Comment",
        operation_description="Retrieve details of a specific comment by ID.",
    ),
)
@method_decorator(
    name="patch",
    decorator=swagger_auto_schema(
        tags=["Comments"],
        operation_summary="Update a Comment",
        operation_description="Update an existing comment's content. Only the comment owner can update it.",
        request_body=CommentWriteSerializer,
        responses={200: CommentSerializer},
    ),
)
@method_decorator(
    name="delete",
    decorator=swagger_auto_schema(
        tags=["Comments"],
        operation_summary="Delete a Comment",
        operation_description="Delete an existing comment. Only the comment owner can delete it.",
    ),
)
class CommentDetailView(ResponseSerializerMixin, generics.RetrieveUpdateDestroyAPIView):
    queryset = Comment.objects.select_related("author", "post")
    serializer_class = CommentSerializer
    response_serializer_class = CommentSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrReadOnly]
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        request = getattr(self, "request", None)
        if request and request.method == "PATCH":
            return CommentWriteSerializer
        return CommentSerializer

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return self._serialize_response(serializer.instance, status.HTTP_200_OK)
