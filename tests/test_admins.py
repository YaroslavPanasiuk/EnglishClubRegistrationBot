"""Granting and revoking admin access.

The important cases are the ones where it must *not* work: a bot cannot turn
@someone into a chat id, so an invitation is a promise to whoever holds that
username at the moment they log in, and everything here exists to keep that
promise narrow.
"""

import pytest

import admins
import configstore
from configstore import normalise_username


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "config.sqlite3"
    monkeypatch.setattr(configstore, "DB_PATH", path)
    configstore.initialise(path)
    return path


class TestNormalisingAUsername:
    @pytest.mark.parametrize(
        "raw",
        ["@olha_k", "olha_k", "Olha_K", "  @Olha_K  ", "t.me/olha_k",
         "https://t.me/olha_k", "telegram.me/OLHA_K", "@@olha_k"],
    )
    def test_the_forms_people_paste_all_reduce_to_one(self, raw):
        assert normalise_username(raw) == "olha_k"

    def test_nothing_in_is_nothing_out(self):
        assert normalise_username("") == ""
        assert normalise_username("   ") == ""
        assert normalise_username(None) == ""


class TestInviting:
    def test_an_invitation_grants_nothing_on_its_own(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        assert configstore.admin_ids() == frozenset()
        assert [i["username"] for i in configstore.admin_invites()] == ["olha_k"]

    def test_inviting_the_same_person_twice_is_not_two_invitations(self, db):
        configstore.invite_admin("@Olha_K", "yarosiuk")
        configstore.invite_admin("olha_k", "someone")
        assert len(configstore.admin_invites()) == 1

    def test_an_invitation_is_recorded_in_the_history(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        entry = configstore.audit_log(limit=1)[0]
        assert entry["changed_by"] == "yarosiuk"
        assert entry["key"] == configstore.ADMIN_AUDIT_KEY
        assert "olha_k" in entry["new_value"]

    def test_an_invitation_bumps_the_version_the_bot_polls(self, db):
        before = configstore.config_version()
        configstore.invite_admin("olha_k", "yarosiuk")
        assert configstore.config_version() > before


class TestClaimingAnInvitation:
    def test_the_invited_username_becomes_an_admin_on_first_login(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        assert configstore.claim_invite(555, "Olha_K", "Оля") is True
        assert configstore.admin_ids() == frozenset({555})

    def test_the_invitation_is_consumed(self, db):
        """A standing invitation is an invitation to whoever later holds the name."""
        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.claim_invite(555, "olha_k")
        assert configstore.admin_invites() == []
        assert configstore.claim_invite(666, "olha_k") is False
        assert configstore.admin_ids() == frozenset({555})

    def test_a_different_username_claims_nothing(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        assert configstore.claim_invite(555, "someone_else") is False
        assert configstore.admin_ids() == frozenset()

    def test_a_login_with_no_username_claims_nothing(self, db):
        """Telegram accounts need not have a username at all."""
        configstore.invite_admin("olha_k", "yarosiuk")
        assert configstore.claim_invite(555, "") is False
        assert configstore.admin_ids() == frozenset()

    def test_who_invited_them_is_kept(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.claim_invite(555, "olha_k", "Оля")
        entry = configstore.admins()[0]
        assert entry["added_by"] == "yarosiuk"
        assert entry["first_name"] == "Оля"

    def test_the_claim_is_recorded_with_the_chat_id(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.claim_invite(555, "olha_k")
        assert "555" in configstore.audit_log(limit=1)[0]["new_value"]

    def test_claiming_without_an_invitation_does_nothing(self, db):
        assert configstore.claim_invite(555, "stranger") is False
        assert configstore.admin_ids() == frozenset()


class TestRevoking:
    def test_access_can_be_taken_back(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.claim_invite(555, "olha_k")
        assert configstore.revoke_admin(555, "yarosiuk") is True
        assert configstore.admin_ids() == frozenset()

    def test_revoking_someone_who_has_no_access_changes_nothing(self, db):
        assert configstore.revoke_admin(555, "yarosiuk") is False

    def test_an_unused_invitation_can_be_cancelled(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        assert configstore.cancel_invite("@Olha_K", "yarosiuk") is True
        assert configstore.admin_invites() == []

    def test_cancelling_stops_the_invitation_being_claimed(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.cancel_invite("olha_k", "yarosiuk")
        assert configstore.claim_invite(555, "olha_k") is False

    def test_a_revocation_is_recorded(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.claim_invite(555, "olha_k")
        configstore.revoke_admin(555, "petro")
        entry = configstore.audit_log(limit=1)[0]
        assert entry["changed_by"] == "petro"
        assert "olha_k" in entry["old_value"]


class TestTheUnionRule:
    def test_env_admins_count(self, db):
        import config

        assert config.ADMIN_CHAT_IDS, "the test environment has no admins at all"
        for chat_id in config.ADMIN_CHAT_IDS:
            assert admins.is_admin(chat_id)

    def test_granted_admins_count_too(self, db):
        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.claim_invite(555, "olha_k")
        assert admins.is_admin(555)
        assert 555 in admins.all_ids()

    def test_a_stranger_does_not(self, db):
        assert admins.is_admin(424242) is False
        assert admins.is_admin(None) is False

    def test_env_admins_are_marked_as_such(self, db):
        import config

        SUPER_ADMIN_CHAT_ID = config.SUPER_ADMIN_CHAT_ID
        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.claim_invite(555, "olha_k")
        assert admins.is_from_env(555) is False
        if SUPER_ADMIN_CHAT_ID:
            assert admins.is_from_env(SUPER_ADMIN_CHAT_ID) is True
            assert admins.is_super_admin(SUPER_ADMIN_CHAT_ID) is True

    def test_a_revocation_is_visible_immediately(self, db):
        """Nothing is cached, because a cached grant is a grant that outlives it."""
        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.claim_invite(555, "olha_k")
        assert admins.is_admin(555)
        configstore.revoke_admin(555, "yarosiuk")
        assert admins.is_admin(555) is False

    def test_a_broken_store_does_not_lock_out_the_env_admins(self, db, monkeypatch):
        import config

        def boom(*args, **kwargs):
            raise RuntimeError("the database is gone")

        monkeypatch.setattr(configstore, "admin_ids", boom)
        assert admins.granted_ids() == frozenset()
        assert admins.is_admin(next(iter(config.ADMIN_CHAT_IDS))) is True

    def test_a_store_from_before_this_feature_reads_as_empty(self, tmp_path, monkeypatch):
        """An existing deployment has no admins table until something writes."""
        path = tmp_path / "old.sqlite3"
        monkeypatch.setattr(configstore, "DB_PATH", path)
        configstore.initialise(path)
        configstore.set_text("MENU", "меню", "fixture")
        with configstore.connect(path) as connection:
            connection.execute("DROP TABLE IF EXISTS admins")
            connection.execute("DROP TABLE IF EXISTS admin_invites")
        assert configstore.admins() == []
        assert configstore.admin_invites() == []
        assert configstore.admin_ids() == frozenset()


class TestTheBotAgrees:
    def test_the_bot_accepts_an_admin_granted_from_the_web(self, db):
        import main

        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.claim_invite(555, "olha_k")
        assert main.is_admin(555) is True

    def test_the_bot_stops_accepting_them_once_revoked(self, db):
        import main

        configstore.invite_admin("olha_k", "yarosiuk")
        configstore.claim_invite(555, "olha_k")
        configstore.revoke_admin(555, "yarosiuk")
        assert main.is_admin(555) is False

    def test_an_invitation_alone_does_not_let_anyone_near_the_bot(self, db):
        import main

        configstore.invite_admin("olha_k", "yarosiuk")
        assert main.is_admin(555) is False
