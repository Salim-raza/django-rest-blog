from rest_framework.test import APIRequestFactory, APITestCase, force_authenticate
from .permissions import CanCreateBlogOrReadOnly
from django.contrib.auth import get_user_model
from unittest.mock import MagicMock, patch
from .models import Comment, Like, Post
from django.test import SimpleTestCase
from rest_framework import status
from django.utils import timezone
from types import SimpleNamespace
from django.urls import reverse
from .serializers import CommentWriteSerializer, PostWriteSerializer
from .views import PostCommentListCreateView, PostViewSet

User = get_user_model()


class BlogAPITestBase(APITestCase):
    def setUp(self):
        self.user1 = User.objects.create_user(
            email="author1@example.com",
            password="StrongPassword123!",
            name="Author One",
            role=User.Role.AUTHOR,
        )
        self.user2 = User.objects.create_user(
            email="author2@example.com",
            password="StrongPassword123!",
            name="Author Two",
            role=User.Role.AUTHOR,
        )

    def authenticate(self, user):
        response = self.client.post(
            reverse("auth-login"),
            {"email": user.email, "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")


class BlogPostAPITests(BlogAPITestBase):
    def test_unauthenticated_access_denied(self):
        response = self.client.get(reverse("post-list"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

        response = self.client.post(
            reverse("post-list"),
            {"title": "Unauthorized", "content": "No token"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_create_list_retrieve_post(self):
        self.authenticate(self.user1)
        create_response = self.client.post(
            reverse("post-list"),
            {
                "title": "First Blog Post",
                "content": "Content of the first blog post.",
                "author": self.user2.id,  # Should be ignored; authenticated user is assigned.
            },
            format="json",
        )
        self.assertEqual(create_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(create_response.data["author"]["id"], self.user1.id)
        post_id = create_response.data["id"]

        # Another authenticated user can view all posts and this specific post.
        self.authenticate(self.user2)
        list_response = self.client.get(reverse("post-list"))
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_response.data), 1)

        detail_response = self.client.get(reverse("post-detail", kwargs={"pk": post_id}))
        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_response.data["title"], "First Blog Post")

    def test_owner_can_update_and_delete_post_others_cannot(self):
        post = Post.objects.create(
            title="Owned Post",
            content="Original content",
            author=self.user1,
        )
        detail_url = reverse("post-detail", kwargs={"pk": post.id})

        # Non-owner forbidden on PUT, PATCH, DELETE.
        self.authenticate(self.user2)
        self.assertEqual(
            self.client.put(detail_url, {"title": "Hacked", "content": "Hacked"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.patch(detail_url, {"title": "Hacked"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(self.client.delete(detail_url).status_code, status.HTTP_403_FORBIDDEN)

        # Owner allowed on PUT, PATCH, DELETE.
        self.authenticate(self.user1)
        put_res = self.client.put(
            detail_url,
            {"title": "Updated Post", "content": "Updated content"},
            format="json",
        )
        self.assertEqual(put_res.status_code, status.HTTP_200_OK)
        self.assertEqual(put_res.data["title"], "Updated Post")

        patch_res = self.client.patch(detail_url, {"title": "Patched Post"}, format="json")
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data["title"], "Patched Post")

        del_res = self.client.delete(detail_url)
        self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Post.objects.filter(pk=post.id).exists())


class LikeAPITests(BlogAPITestBase):
    def setUp(self):
        super().setUp()
        self.post = Post.objects.create(
            title="Likeable Post",
            content="Like me",
            author=self.user1,
        )
        self.like_url = reverse("post-like", kwargs={"pk": self.post.id})

    def test_like_duplicate_prevention_and_unlike(self):
        # User can like another user's post.
        self.authenticate(self.user2)
        res = self.client.post(self.like_url)
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["likes_count"], 1)

        # Duplicate like prevented.
        dup_res = self.client.post(self.like_url)
        self.assertEqual(dup_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Owner can also like their own post.
        self.authenticate(self.user1)
        own_res = self.client.post(self.like_url)
        self.assertEqual(own_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(own_res.data["likes_count"], 2)

        # Verify post detail shows accurate likes_count and is_liked.
        detail_res = self.client.get(reverse("post-detail", kwargs={"pk": self.post.id}))
        self.assertEqual(detail_res.data["likes_count"], 2)
        self.assertTrue(detail_res.data["is_liked"])

        # Unlike post.
        unlike_res = self.client.delete(self.like_url)
        self.assertEqual(unlike_res.status_code, status.HTTP_200_OK)
        self.assertEqual(unlike_res.data["likes_count"], 1)

        # Unliking again returns 404.
        unlike_again = self.client.delete(self.like_url)
        self.assertEqual(unlike_again.status_code, status.HTTP_404_NOT_FOUND)


class CommentAPITests(BlogAPITestBase):
    def setUp(self):
        super().setUp()
        self.post = Post.objects.create(
            title="Commentable Post",
            content="Leave a comment",
            author=self.user1,
        )
        self.comments_url = reverse("post-comments", kwargs={"pk": self.post.id})

    def test_add_list_update_delete_comments_with_owner_permissions(self):
        # User 2 comments on User 1's post.
        self.authenticate(self.user2)
        create_res = self.client.post(
            self.comments_url,
            {"content": "Great post!"},
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        comment_id = create_res.data["id"]
        self.assertEqual(create_res.data["author"]["id"], self.user2.id)
        self.assertEqual(create_res.data["post"], self.post.id)

        # User 1 comments on their own post and views all comments.
        self.authenticate(self.user1)
        self.client.post(self.comments_url, {"content": "Thanks!"}, format="json")

        list_res = self.client.get(self.comments_url)
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.data), 2)

        # Post detail reports accurate comments_count.
        post_res = self.client.get(reverse("post-detail", kwargs={"pk": self.post.id}))
        self.assertEqual(post_res.data["comments_count"], 2)

        # User 1 cannot modify or delete User 2's comment.
        comment_url = reverse("comment-detail", kwargs={"pk": comment_id})
        self.assertEqual(
            self.client.patch(comment_url, {"content": "Edited"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(self.client.delete(comment_url).status_code, status.HTTP_403_FORBIDDEN)

        # User 2 can PATCH and DELETE their own comment (PUT is disabled).
        self.authenticate(self.user2)
        self.assertEqual(
            self.client.put(comment_url, {"content": "Updated comment"}, format="json").status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        patch_res = self.client.patch(comment_url, {"content": "Patched comment"}, format="json")
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data["content"], "Patched comment")

        del_res = self.client.delete(comment_url)
        self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Comment.objects.filter(pk=comment_id).exists())


class SwaggerDocsTests(APITestCase):
    def test_swagger_and_redoc_endpoints(self):
        swagger_ui = self.client.get(reverse("schema-swagger-ui"))
        self.assertEqual(swagger_ui.status_code, status.HTTP_200_OK)

        redoc_ui = self.client.get(reverse("schema-redoc"))
        self.assertEqual(redoc_ui.status_code, status.HTTP_200_OK)

        schema_json = self.client.get("/swagger.json")
        self.assertEqual(schema_json.status_code, status.HTTP_200_OK)
        data = schema_json.json()
        self.assertIn("Bearer", data.get("securityDefinitions", {}))
        self.assertIn("/auth/register/", data.get("paths", {}))
        self.assertIn("/auth/send-otp/", data.get("paths", {}))
        self.assertIn("/auth/reset-password/", data.get("paths", {}))
        self.assertIn("/blog/posts/", data.get("paths", {}))


class BlogPostRoleMockTests(SimpleTestCase):
    """Unit tests for blog role permissions using mock data without hitting the database."""

    def setUp(self):
        self.factory = APIRequestFactory()
        self.list_url = reverse("post-list")
        self.detail_url = reverse("post-detail", kwargs={"pk": 1})
        self.mock_viewer = MagicMock(
            is_authenticated=True,
            is_superuser=False,
            role=User.Role.VIEWER,
            id=99,
            pk=99,
        )
        self.mock_author = MagicMock(
            is_authenticated=True,
            is_superuser=False,
            role=User.Role.AUTHOR,
            id=10,
            pk=10,
        )
        self.mock_post = SimpleNamespace(
            id=1,
            title="Mock Blog Post",
            slug="mock-blog-post",
            content="Mocked content for role testing",
            author=SimpleNamespace(id=10, name="Mock Author", email="mockauthor@example.com"),
            _likes_count=3,
            _comments_count=2,
            _is_liked=False,
            created_at=timezone.now(),
            updated_at=timezone.now(),
        )

    def test_can_create_blog_permission_with_mock_users(self):
        permission = CanCreateBlogOrReadOnly()
        mock_view = MagicMock()

        for method in ("GET", "HEAD", "OPTIONS"):
            req = SimpleNamespace(method=method, user=self.mock_viewer)
            self.assertTrue(permission.has_permission(req, mock_view))

        for method in ("POST", "PUT", "PATCH", "DELETE"):
            viewer_req = SimpleNamespace(method=method, user=self.mock_viewer)
            self.assertFalse(permission.has_permission(viewer_req, mock_view))

            author_req = SimpleNamespace(method=method, user=self.mock_author)
            self.assertTrue(permission.has_permission(author_req, mock_view))

    def test_viewer_mock_can_view_posts_but_cannot_create_update_or_delete(self):
        list_view = PostViewSet.as_view({"get": "list", "post": "create"})
        detail_view = PostViewSet.as_view(
            {"get": "retrieve", "put": "update", "patch": "partial_update", "delete": "destroy"}
        )

        with patch.object(PostViewSet, "get_queryset", return_value=[self.mock_post]):
            list_req = self.factory.get(self.list_url)
            force_authenticate(list_req, user=self.mock_viewer)
            list_res = list_view(list_req)
            self.assertEqual(list_res.status_code, status.HTTP_200_OK)
            self.assertEqual(len(list_res.data), 1)
            self.assertEqual(list_res.data[0]["title"], "Mock Blog Post")

        with patch.object(PostViewSet, "get_object", return_value=self.mock_post):
            detail_req = self.factory.get(self.detail_url)
            force_authenticate(detail_req, user=self.mock_viewer)
            detail_res = detail_view(detail_req, pk=1)
            self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
            self.assertEqual(detail_res.data["title"], "Mock Blog Post")

        create_req = self.factory.post(
            self.list_url,
            {"title": "Blocked", "content": "Viewer cannot create"},
            format="json",
        )
        force_authenticate(create_req, user=self.mock_viewer)
        self.assertEqual(list_view(create_req).status_code, status.HTTP_403_FORBIDDEN)

        put_req = self.factory.put(self.detail_url, {"title": "Edit", "content": "Edit"}, format="json")
        force_authenticate(put_req, user=self.mock_viewer)
        self.assertEqual(detail_view(put_req, pk=1).status_code, status.HTTP_403_FORBIDDEN)

        patch_req = self.factory.patch(self.detail_url, {"title": "Edit"}, format="json")
        force_authenticate(patch_req, user=self.mock_viewer)
        self.assertEqual(detail_view(patch_req, pk=1).status_code, status.HTTP_403_FORBIDDEN)

        del_req = self.factory.delete(self.detail_url)
        force_authenticate(del_req, user=self.mock_viewer)
        self.assertEqual(detail_view(del_req, pk=1).status_code, status.HTTP_403_FORBIDDEN)

    def test_author_mock_can_create_and_view_posts(self):
        list_view = PostViewSet.as_view({"get": "list", "post": "create"})

        self.assertEqual(list(PostWriteSerializer.Meta.fields), ["title", "content"])

        mock_serializer = MagicMock()
        mock_serializer.instance = self.mock_post
        mock_serializer.data = {"title": "Mock Blog Post", "content": "Mocked content for role testing"}

        with patch.object(PostViewSet, "get_serializer", return_value=mock_serializer):
            # Request without any userId/authorId/author, and also verify fake userId is ignored.
            create_req = self.factory.post(
                self.list_url,
                {
                    "title": "Mock Blog Post",
                    "content": "Mocked content for role testing",
                    "userId": 999,
                    "author": 999,
                },
                format="json",
            )
            force_authenticate(create_req, user=self.mock_author)
            create_res = list_view(create_req)

        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(create_res.data["title"], "Mock Blog Post")
        self.assertEqual(create_res.data["author"]["id"], self.mock_author.id)
        mock_serializer.is_valid.assert_called_once_with(raise_exception=True)
        mock_serializer.save.assert_called_once_with(author=self.mock_author)

        # Unauthenticated request returns 401 Unauthorized.
        unauth_req = self.factory.post(
            self.list_url,
            {"title": "No Auth", "content": "Should fail"},
            format="json",
        )
        self.assertEqual(list_view(unauth_req).status_code, status.HTTP_401_UNAUTHORIZED)

        with patch.object(PostViewSet, "get_queryset", return_value=[self.mock_post]):
            list_req = self.factory.get(self.list_url)
            force_authenticate(list_req, user=self.mock_author)
            list_res = list_view(list_req)

        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.data), 1)
        self.assertEqual(list_res.data[0]["title"], "Mock Blog Post")

    def test_logged_in_user_mock_can_comment_without_author_field(self):
        self.assertEqual(list(CommentWriteSerializer.Meta.fields), ["content"])

        comments_url = reverse("post-comments", kwargs={"pk": 1})
        comment_view = PostCommentListCreateView.as_view()

        mock_comment = SimpleNamespace(
            id=5,
            post=SimpleNamespace(pk=1),
            author=SimpleNamespace(id=99, name="Mock Viewer", email="mockviewer@example.com"),
            content="Nice post!",
            created_at=timezone.now(),
            updated_at=timezone.now(),
        )
        mock_serializer = MagicMock()
        mock_serializer.instance = mock_comment
        mock_serializer.data = {"content": "Nice post!"}

        with (
            patch.object(PostCommentListCreateView, "get_post", return_value=self.mock_post),
            patch.object(PostCommentListCreateView, "get_serializer", return_value=mock_serializer),
        ):
            req = self.factory.post(
                comments_url,
                {"content": "Nice post!", "author": 10, "userId": 10},
                format="json",
            )
            force_authenticate(req, user=self.mock_viewer)
            res = comment_view(req, pk=1)

        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["content"], "Nice post!")
        self.assertEqual(res.data["author"]["id"], self.mock_viewer.id)
        mock_serializer.is_valid.assert_called_once_with(raise_exception=True)
        mock_serializer.save.assert_called_once_with(post=self.mock_post, author=self.mock_viewer)

        unauth_req = self.factory.post(comments_url, {"content": "No auth"}, format="json")
        self.assertEqual(comment_view(unauth_req, pk=1).status_code, status.HTTP_401_UNAUTHORIZED)
