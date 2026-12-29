"""The Flask layer: the gate as `before_request`, the flows as routes, the
pages as Jinja templates.

Invariants: decides nothing itself. It turns a Flask request into a
`flows.Req`, calls the flow, and turns its `flows.Out` into a response; the
gate's decision is `gate.decide`'s. The gate is one `before_request` over the
whole app, never a per-route check: Flask runs it before routing fails, so an
unknown path answers exactly like a known one.

    from auth import flask_layer
    flask_layer.init_app(app)            # settings from the environment
    ...
    principal = flask_layer.principal()  # in the repo's own routes

Bodies are bounded while they stream in (Werkzeug refuses past the limit with
413), so a hostile caller can't make the server hold megabytes.
"""

from flask import Blueprint, Response, g, jsonify, redirect, render_template, request

from auth import flows, gate, keys, mail, settings, signup, store

#: Every form is a few short fields; the passkey JSON is a few kilobytes.
FORM_LIMIT = 8 * 1024
JSON_LIMIT = 64 * 1024


def principal():
    """Whoever the gate let through: a `gate.Principal`, or None on a public path."""
    return g.get("auth_principal")


def auth():
    """The running app's `gate.Auth`."""
    from flask import current_app
    return current_app.extensions["auth"]


def _req(principal_):
    request.max_content_length = JSON_LIMIT
    request.max_form_memory_size = FORM_LIMIT
    data = None
    if request.is_json:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            data = None
    return flows.Req(
        method=request.method, path=request.path,
        form=request.form.to_dict(flat=True), form_lists=request.form.to_dict(flat=False),
        json=data, query=request.args.to_dict(flat=True), cookies=dict(request.cookies),
        headers={k.lower(): v for k, v in request.headers.items()}, principal=principal_)


def _response(a, out):
    if out.template is not None:
        response = Response(render_template(out.template, **out.ctx), out.status,
                            mimetype="text/html")
        response.headers.update(gate.PAGE_HEADERS)
    elif out.location is not None:
        response = redirect(out.location, out.status)
    elif out.raw_json is not None:
        response = Response(out.raw_json, out.status, mimetype="application/json")
    else:
        response = jsonify(out.json)
        response.status_code = out.status
    response.headers["Cache-Control"] = gate.NO_STORE
    for cookie in out.cookies:
        name, value, max_age = cookie[:3]
        flags = a.cookie_flags(max_age)
        if len(cookie) > 3:
            flags.update(cookie[3])
        response.set_cookie(name, value, **flags)
    for task in out.after:
        # After the response has gone (WSGI close), so its timing says nothing.
        response.call_on_close(task)
    return response


def _view(a, flow):
    def view(**kwargs):
        return _response(a, flow(a, _req(principal()), **kwargs))
    view.__name__ = flow.__name__
    return view


def _refusal(outcome):
    if outcome == "login":
        return redirect(gate.login_redirect(request.path), 303)
    if outcome == "forbidden":
        response = jsonify({"error": "forbidden"})
        response.status_code = 403
    else:
        response = jsonify({"error": "unauthenticated"})
        response.status_code = 401
    return response


def init_app(app, cfg=None, mail_transport=None, extensions=()):
    """Check the settings, open the key and the mailer, migrate the auth
    tables, and wire the gate and the routes in. Each extension (a module like
    `auth.machine_tokens`) has `setup(auth)` and its own `ROUTES`, in
    `flows.ROUTES`'s shape."""
    cfg = cfg or settings.Settings.from_config()
    cfg.check()
    dev_secret = keys.load_or_create_secret(cfg.dev_login_file) if cfg.dev else None
    key = keys.load_key(cfg.secret_key_file)
    store.migrate(cfg.db_path)
    a = gate.Auth(cfg, key, mail.make_mailer(cfg, mail_transport), dev_secret)
    app.extensions["auth"] = a
    extra_routes = []
    for extension in extensions:
        extension.setup(a)
        extra_routes += extension.ROUTES

    bp = Blueprint("auth", __name__, template_folder="templates", static_folder="static",
                   static_url_path="/auth/static")
    for methods, rule, flow in [*flows.ROUTES, *signup.ROUTES, *extra_routes]:
        bp.add_url_rule(rule, flow.__name__, _view(a, flow), methods=list(methods))
    app.register_blueprint(bp)

    def auth_gate():
        outcome, who = gate.decide(a, request.method, request.path, request.headers,
                                   request.cookies)
        g.auth_principal = who
        if outcome != "go":
            return _refusal(outcome)
        return None

    # First of the app's before_request hooks, whenever init_app is called: a
    # repo hook that ran earlier would do its work for callers nobody let in.
    # A hook that must come first anyway (a canonical-host redirect, which
    # reveals nothing) is put before it deliberately, after this call.
    app.before_request_funcs.setdefault(None, []).insert(0, auth_gate)

    @app.after_request
    def auth_headers(response):
        raw = gate.renews_cookie(a, g.get("auth_principal"),
                                 response.headers.getlist("Set-Cookie"))
        if raw:
            response.set_cookie(a.session_cookie, raw, **a.cookie_flags(settings.SIGN_IN_LIFETIME))
        for name, value in gate.SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    return a
