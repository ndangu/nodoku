"""Production WSGI entry point and application initialization.

- Start command: gunicorn "nodoku.wsgi:app" --bind 0.0.0.0:$PORT
- AI wording only when ANTHROPIC_API_KEY is set on the host; otherwise the
  templates -> a public deploy costs nothing by default.
- Cache in memory only: a free host's disk is wiped on every restart.
- One proxy hop trusted (the host's load balancer) -> the rate limits see
  each visitor's own address instead of the proxy's.
"""

from werkzeug.middleware.proxy_fix import ProxyFix

from nodoku.app import _client, create_app
from nodoku.cache import ExplanationCache
from nodoku.explain import PROMPT_VERSION


llm = _client()
cache = ExplanationCache(llm.model, PROMPT_VERSION) if llm else None
app = create_app(llm, cache=cache)
# the rightmost x-forwarded-for entry is the one the host's proxy added
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)
