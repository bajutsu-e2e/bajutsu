"""Structural tests for the Account screen (BE-0571 unit 4).

The markup ships from the index and the JS as the serve.account.mjs ES module. The routes and their
gates are covered in test_account.py; here we pin that the screen is wired into the header and the
screen registry, and that the module says why a role or login is absent instead of leaving a blank.
"""

from __future__ import annotations

import re
from pathlib import Path

from _shared import _get, _serve, project

from bajutsu import serve as srv


def _fetch(tmp_path: Path, *routes: str) -> list[str]:
    scn_dir, cfg, runs = project(tmp_path)
    server, port = _serve(
        srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    )
    try:
        return [_get(port, route)[1].decode("utf-8") for route in routes]
    finally:
        server.shutdown()
        server.server_close()


def test_the_account_entry_and_screen_ship_in_the_index(tmp_path: Path) -> None:
    [index] = _fetch(tmp_path, "/")
    assert 'data-screen="account"' in index
    assert 'id="view-account"' in index
    for testid in ("account.rows", "account.note", "account.signout"):
        assert f'data-testid="{testid}"' in index
    # Hidden until the module has read the caller: a local serve never shows a dead button.
    tag = re.search(r'<button[^>]*\bid="account-signout"[^>]*>', index)
    assert tag and "hidden" in tag.group(0)


def test_the_screen_is_registered_and_loads_when_opened(tmp_path: Path) -> None:
    core, share, entry = _fetch(
        tmp_path, "/serve.core.mjs", "/serve.share.mjs", "/serve.author.mjs"
    )
    assert "account:'Account'" in core
    assert "if(screen==='account')hook('loadAccount')()" in core
    assert "['settings','account','admin']" in share
    assert "initAccountView();" in entry


def test_the_module_signs_out_then_reloads_and_explains_missing_values(tmp_path: Path) -> None:
    [module] = _fetch(tmp_path, "/serve.account.mjs")
    assert "fetch('/api/logout', {method: 'POST'})" in module
    assert "location.assign('/')" in module
    # A null role is "no role limits this session", never an empty row read as no permissions.
    assert "No role limits this session" in module
    assert "a.kind === 'local'" in module  # no session cookie to end, so no button
    assert "esc(value)" in module  # the login name is a GitHub login the server did not choose


def test_signing_out_does_not_bounce_back_through_the_sign_in_provider(tmp_path: Path) -> None:
    core, module = _fetch(tmp_path, "/serve.core.mjs", "/serve.account.mjs")
    # Sign out leaves a flag that makes the next 401 show a Sign in screen instead of redirecting.
    assert "sessionStorage.setItem('bj-signed-out', '1')" in module
    assert "_bjShowSignedOut();return;" in core
    assert 'data-testid="signedout.signin"' in core
    # A refused or offline sign-out re-enables the button instead of leaving it dead.
    assert "r.ok || r.status === 401" in module  # the only branch that keeps it disabled
    assert module.index("location.assign('/')") < module.index("btn.disabled = false")


def test_the_personal_key_section_ships_hidden_and_the_module_drives_its_routes(
    tmp_path: Path,
) -> None:
    index, module = _fetch(tmp_path, "/", "/serve.account.mjs")
    for testid in ("account.keys", "account.key-name", "account.key-issue", "account.key-list"):
        assert f'data-testid="{testid}"' in index
    # Hidden until the module has read the caller: only a GitHub session on a database has keys.
    tag = re.search(r'<div[^>]*\bid="account-keys"[^>]*>', index)
    assert tag and "hidden" in tag.group(0)
    assert "a.kind === 'github' && a.roleGated" in module
    assert "'/api/account/keys'" in module
    assert "encodeURIComponent(id), 'DELETE')" in module
    # Names come from the user and the secret from the server; both are escaped into the page.
    assert "esc(k.name)" in module and "esc(d.key)" in module
    assert "esc(d.signingKey)" in module and "account.signing-key-value" in module
