# docs/specs/host-on-fe-pro-Q.md §4.1. Pinned to the exact patch tag, not a
# floating minor tag -- a floating tag would silently move the production
# interpreter on an unrelated rebuild. Matches the laptop's Python exactly,
# which is what makes the host's own (older, irrelevant) Python moot.
FROM python:3.14.5-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# symr (2011), Symr's own account on fe-pro (SERVER.md, "Accounts"), which owns
# /srv/stacks/symr/data on the host. Not the shared svc (2003) since accounts and
# sign-in (docs/specs/accounts-AB1.md): data/ holds password hashes and the key
# that decrypts second-factor secrets, which no other svc service may read. Every writable
# path is under /data (host-on-fe-pro-Q.md §4.4), so /app stays root-owned:
# the service can't rewrite its own code. No bytecode cache for the same reason.
ENV PYTHONDONTWRITEBYTECODE=1
RUN groupadd --gid 2011 symr && useradd --uid 2011 --gid 2011 --create-home symr
USER 2011:2011

EXPOSE 45660

CMD ["python", "serve.py"]
