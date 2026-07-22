"""Tests for init hook installation."""

from git_overlay.init import POST_CHECKOUT_HOOK


def test_post_checkout_hook_skips_branch_checkout() -> None:
    assert "0000000000000000000000000000000000000000" in POST_CHECKOUT_HOOK
    assert '|| exit 0' in POST_CHECKOUT_HOOK
