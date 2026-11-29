from django.contrib.auth import get_user_model
from rest_framework import serializers
from .models import Comment, Post
User = get_user_model()


class AuthorSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "name", "email"]
        read_only_fields = fields


class PostWriteSerializer(serializers.ModelSerializer):
    """Write serializer for blog posts accepting only title and content (author comes from request.user)."""

    class Meta:
        model = Post
        fields = ["title", "content"]

    def validate_title(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Title cannot be blank.")
        return cleaned

    def validate_content(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Content cannot be blank.")
        return cleaned


class PostSerializer(PostWriteSerializer):
    """Read serializer for blog posts including author info, like count, and comment count."""

    author = AuthorSummarySerializer(read_only=True)
    likes_count = serializers.SerializerMethodField()
    comments_count = serializers.SerializerMethodField()
    is_liked = serializers.SerializerMethodField()

    class Meta(PostWriteSerializer.Meta):
        fields = [
            "id",
            "title",
            "slug",
            "content",
            "author",
            "likes_count",
            "comments_count",
            "is_liked",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "slug",
            "author",
            "likes_count",
            "comments_count",
            "is_liked",
            "created_at",
            "updated_at",
        ]

    def get_likes_count(self, obj):
        annotated = getattr(obj, "_likes_count", None)
        return annotated if annotated is not None else obj.likes.count()

    def get_comments_count(self, obj):
        annotated = getattr(obj, "_comments_count", None)
        return annotated if annotated is not None else obj.comments.count()

    def get_is_liked(self, obj):
        annotated = getattr(obj, "_is_liked", None)
        if annotated is not None:
            return annotated
        request = self.context.get("request")
        if request and request.user and request.user.is_authenticated:
            return obj.likes.filter(user=request.user).exists()
        return False


class CommentWriteSerializer(serializers.ModelSerializer):
    """Write serializer for comments accepting only content (author comes from request.user)."""

    class Meta:
        model = Comment
        fields = ["content"]

    def validate_content(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Comment content cannot be blank.")
        return cleaned


class CommentSerializer(CommentWriteSerializer):
    """Read serializer for blog post comments including post ID and author summary."""

    author = AuthorSummarySerializer(read_only=True)
    post = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta(CommentWriteSerializer.Meta):
        fields = [
            "id",
            "post",
            "author",
            "content",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "post", "author", "created_at", "updated_at"]
