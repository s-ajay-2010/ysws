from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model
from django.contrib.sessions.backends.db import SessionStore

User = get_user_model()
u = User.objects.filter(hca_id="dev1").first() or User.objects.create_user(
    "dev1", email="dev@example.com", display_name="Dev"
)
s = SessionStore()
s[SESSION_KEY] = str(u.pk)
s[BACKEND_SESSION_KEY] = "apps.accounts.backends.HackClubAuthBackend"
s[HASH_SESSION_KEY] = u.get_session_auth_hash()
s.create()
print("SESSION KEY:", s.session_key)
