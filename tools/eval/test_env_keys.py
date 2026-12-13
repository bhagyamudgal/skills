import pathlib
import subprocess
import sys
import tempfile
import unittest

ENV_KEYS = pathlib.Path(__file__).resolve().parent.parent / "env-keys" / "env-keys"
USAGE_EXIT = 2
UNREADABLE_EXIT = 1
SECRET_VALUE = "s3cr3t-value-that-must-not-print"

ENV_TEXT = f"""# local settings
PORT=8010
DB_HOST=localhost
DB_PORT=5432
POSTGRES_DB=app_db
NODE_ENV=development
LOG_OTP_TO_CONSOLE=true
export FRONTEND_URL="http://localhost:3010/en"
DATABASE_URL=postgres://app:{SECRET_VALUE}@db.internal:5432/app_db?sslmode=require&password={SECRET_VALUE}
LOOPBACK_URL=http://[::1]:8080/api
JWT_SECRET={SECRET_VALUE}
API_KEY=true
PGPASSWORD=on
ADMINPASSWORD_NAME=hunter2
ACCESSKEY_NAME=fixture-access-id
STATIC_OTP=000000
REDIS_HOST=default:{SECRET_VALUE}@cache.internal
CACHE_HOST=default:12345
SCHEMELESS_URL=not a url
BADPORT_URL=http://db.internal:99999999/app
SLASH_URL=postgres://app:12/{SECRET_VALUE}@db.internal/app
HASH_URL=postgres://app:12#{SECRET_VALUE}@db.internal/app
QUERY_URL=postgres://app:12?{SECRET_VALUE}@db.internal/app
SEMICOLON_URL=sqlserver://localhost;database=app;user=SA;password={SECRET_VALUE};encrypt=true
PARAMETER_URL=mysql://db.internal/app;password={SECRET_VALUE}
APP_NAME='backend'   # the service
EMPTY_FLAG=
SMTP_PORT=25
SMTP_PORT=2525
BLOCK_NAME="-----BEGIN FIXTURE-----
INNER_NAME=leaked
AbCdEfGhIjKlMnOpQrStUv==
-----END FIXTURE-----"
AFTER_PEM_PORT=9000
"""


class EnvKeysCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="env-keys-")
        self.addCleanup(directory.cleanup)
        self.directory = pathlib.Path(directory.name)

    def _run(self, *arguments):
        return subprocess.run(
            [sys.executable, "-I", str(ENV_KEYS), *arguments],
            capture_output=True, text=True, check=False)

    def _run_on(self, text, *keys):
        env_file = self.directory / "fixture.env"
        env_file.write_bytes(text.encode("utf-8"))
        return self._run(str(env_file), *keys)


class CleanFileTest(EnvKeysCase):
    def _read_key(self, key):
        return self._run_on(ENV_TEXT, key).stdout.strip()

    def test_prints_a_port(self):
        self.assertEqual(self._read_key("DB_PORT"), "DB_PORT=5432")

    def test_prints_a_bare_host(self):
        self.assertEqual(self._read_key("DB_HOST"), "DB_HOST=localhost")

    def test_prints_a_database_name(self):
        self.assertEqual(self._read_key("POSTGRES_DB"), "POSTGRES_DB=app_db")

    def test_prints_the_environment_name(self):
        self.assertEqual(self._read_key("NODE_ENV"), "NODE_ENV=development")

    def test_prints_a_flag_whatever_its_name(self):
        self.assertEqual(self._read_key("LOG_OTP_TO_CONSOLE"), "LOG_OTP_TO_CONSOLE=true")

    def test_prints_a_quoted_url_after_an_export_prefix(self):
        self.assertEqual(self._read_key("FRONTEND_URL"), "FRONTEND_URL=http://localhost:3010/en")

    def test_strips_credentials_and_query_from_a_url(self):
        self.assertEqual(self._read_key("DATABASE_URL"),
                         "DATABASE_URL=postgres://db.internal:5432/app_db")

    def test_prints_a_url_with_an_ipv6_host(self):
        self.assertEqual(self._read_key("LOOPBACK_URL"), "LOOPBACK_URL=http://[::1]:8080/api")

    def test_hides_a_secret_named_key(self):
        self.assertEqual(self._read_key("JWT_SECRET"), "JWT_SECRET=<hidden>")

    def test_hides_a_secret_named_key_even_when_its_value_is_a_flag(self):
        self.assertEqual(self._read_key("API_KEY"), "API_KEY=<hidden>")

    def test_hides_a_key_with_a_secret_word_glued_to_another(self):
        self.assertEqual(self._read_key("PGPASSWORD"), "PGPASSWORD=<hidden>")

    def test_hides_a_glued_secret_word_under_an_allowed_suffix(self):
        self.assertEqual(self._read_key("ADMINPASSWORD_NAME"), "ADMINPASSWORD_NAME=<hidden>")

    def test_hides_a_glued_key_word_under_an_allowed_suffix(self):
        self.assertEqual(self._read_key("ACCESSKEY_NAME"), "ACCESSKEY_NAME=<hidden>")

    def test_hides_a_key_outside_the_allowlist(self):
        self.assertEqual(self._read_key("STATIC_OTP"), "STATIC_OTP=<hidden>")

    def test_hides_a_host_that_carries_credentials(self):
        self.assertEqual(self._read_key("REDIS_HOST"), "REDIS_HOST=<hidden>")

    def test_hides_a_host_with_a_colon(self):
        self.assertEqual(self._read_key("CACHE_HOST"), "CACHE_HOST=<hidden>")

    def test_hides_a_url_with_no_scheme(self):
        self.assertEqual(self._read_key("SCHEMELESS_URL"), "SCHEMELESS_URL=<hidden>")

    def test_hides_a_url_whose_port_does_not_parse(self):
        self.assertEqual(self._read_key("BADPORT_URL"), "BADPORT_URL=<hidden>")

    def test_hides_a_url_whose_password_holds_a_slash(self):
        self.assertEqual(self._read_key("SLASH_URL"), "SLASH_URL=<hidden>")

    def test_hides_a_url_whose_password_holds_a_hash(self):
        self.assertEqual(self._read_key("HASH_URL"), "HASH_URL=<hidden>")

    def test_hides_a_url_whose_password_holds_a_question_mark(self):
        self.assertEqual(self._read_key("QUERY_URL"), "QUERY_URL=<hidden>")

    def test_hides_a_url_with_parameters_in_its_authority(self):
        self.assertEqual(self._read_key("SEMICOLON_URL"), "SEMICOLON_URL=<hidden>")

    def test_hides_a_url_with_parameters_in_its_path(self):
        self.assertEqual(self._read_key("PARAMETER_URL"), "PARAMETER_URL=<hidden>")

    def test_drops_quotes_and_a_trailing_comment(self):
        self.assertEqual(self._read_key("APP_NAME"), "APP_NAME=backend")

    def test_prints_an_empty_value_as_empty(self):
        self.assertEqual(self._read_key("EMPTY_FLAG"), "EMPTY_FLAG=")

    def test_the_last_definition_of_a_key_wins(self):
        self.assertEqual(self._read_key("SMTP_PORT"), "SMTP_PORT=2525")

    def test_reports_a_key_the_file_does_not_define(self):
        self.assertEqual(self._read_key("MISSING_PORT"), "MISSING_PORT=<unset>")

    def test_hides_a_multi_line_value(self):
        self.assertEqual(self._read_key("BLOCK_NAME"), "BLOCK_NAME=<hidden>")

    def test_a_line_inside_a_multi_line_value_is_not_a_key(self):
        self.assertEqual(self._read_key("INNER_NAME"), "INNER_NAME=<unset>")

    def test_reads_the_key_after_a_closed_multi_line_value(self):
        self.assertEqual(self._read_key("AFTER_PEM_PORT"), "AFTER_PEM_PORT=9000")

    def test_lists_every_key_in_file_order_when_none_is_named(self):
        keys = [line.split("=", 1)[0] for line in self._run_on(ENV_TEXT).stdout.splitlines()]
        self.assertEqual(keys[:4], ["PORT", "DB_HOST", "DB_PORT", "POSTGRES_DB"])

    def test_a_full_listing_never_prints_a_secret_value(self):
        listing = self._run_on(ENV_TEXT)
        self.assertNotIn(SECRET_VALUE, listing.stdout + listing.stderr)

    def test_a_fully_read_file_prints_nothing_on_stderr(self):
        self.assertEqual(self._run_on(ENV_TEXT).stderr, "")


class UnreadLinesTest(EnvKeysCase):
    ESCAPED_QUOTE = f'PORT=1\nA_URL="postgres://app:pa\\"{SECRET_VALUE}@db.internal/app"\nLATER_PORT=2\n'
    TEXT_AFTER_QUOTE = f'A_URL="http://app:12"@{SECRET_VALUE}"\nLATER_PORT=2\n'
    EVEN_QUOTES = 'A_PEM="a "b" c\nINNER_NAME=leaked\n'
    UNTERMINATED = 'A_PEM="begin\nINNER_NAME=leaked\n'
    APOSTROPHE = "APP_TITLE=Bob's app\nLATER_PORT=2\n"
    REDEFINED = 'PORT=1\nA_PEM="a\\"\nPORT=2\n'
    NOT_AN_ASSIGNMENT = "PORT=1\nthis line assigns nothing\nLATER_PORT=2\n"
    TRAILING_BACKSLASH = 'A_NAME="abc\\\\"\nLATER_PORT=2\n'
    GLUED_HASH = 'A_NAME="abc"#tail\nLATER_PORT=2\n'
    BACKTICK_BLOCK = "CERT_X=`-----BEGIN\nINNER_NAME=leaked\nMIIBfixture==\n-----END`\nAFTER_PORT=7\n"

    def test_hides_a_value_with_an_escaped_quote(self):
        self.assertEqual(self._run_on(self.ESCAPED_QUOTE, "A_URL").stdout.strip(), "A_URL=<hidden>")

    def test_hides_every_key_after_a_line_it_cannot_read(self):
        self.assertEqual(self._run_on(self.ESCAPED_QUOTE, "LATER_PORT").stdout.strip(),
                         "LATER_PORT=<hidden>")

    def test_still_prints_a_key_before_the_line_it_cannot_read(self):
        self.assertEqual(self._run_on(self.ESCAPED_QUOTE, "PORT").stdout.strip(), "PORT=1")

    def test_a_listing_stops_at_the_line_it_cannot_read(self):
        self.assertEqual(self._run_on(self.ESCAPED_QUOTE).stdout, "PORT=1\n")

    def test_names_the_line_it_stopped_at(self):
        self.assertIn("line 2", self._run_on(self.ESCAPED_QUOTE).stderr)

    def test_the_stop_notice_never_prints_a_secret_value(self):
        self.assertNotIn(SECRET_VALUE, self._run_on(self.ESCAPED_QUOTE).stderr)

    def test_hides_a_value_with_text_after_its_closing_quote(self):
        self.assertEqual(self._run_on(self.TEXT_AFTER_QUOTE, "A_URL").stdout.strip(),
                         "A_URL=<hidden>")

    def test_hides_keys_after_a_first_line_with_paired_quotes(self):
        self.assertEqual(self._run_on(self.EVEN_QUOTES, "INNER_NAME").stdout.strip(),
                         "INNER_NAME=<hidden>")

    def test_hides_keys_after_an_unterminated_quote(self):
        self.assertEqual(self._run_on(self.UNTERMINATED, "INNER_NAME").stdout.strip(),
                         "INNER_NAME=<hidden>")

    def test_hides_keys_after_an_unquoted_value_with_a_quote_character(self):
        self.assertEqual(self._run_on(self.APOSTROPHE, "LATER_PORT").stdout.strip(),
                         "LATER_PORT=<hidden>")

    def test_hides_a_key_redefined_after_the_line_it_cannot_read(self):
        self.assertEqual(self._run_on(self.REDEFINED, "PORT").stdout.strip(), "PORT=<hidden>")

    def test_hides_keys_after_a_line_that_is_not_an_assignment(self):
        self.assertEqual(self._run_on(self.NOT_AN_ASSIGNMENT, "LATER_PORT").stdout.strip(),
                         "LATER_PORT=<hidden>")

    def test_hides_keys_after_a_quoted_value_that_ends_in_a_backslash(self):
        self.assertEqual(self._run_on(self.TRAILING_BACKSLASH, "LATER_PORT").stdout.strip(),
                         "LATER_PORT=<hidden>")

    def test_hides_keys_after_a_hash_glued_to_a_closing_quote(self):
        self.assertEqual(self._run_on(self.GLUED_HASH, "LATER_PORT").stdout.strip(),
                         "LATER_PORT=<hidden>")

    def test_a_line_inside_a_backtick_block_is_not_a_key(self):
        self.assertEqual(self._run_on(self.BACKTICK_BLOCK, "INNER_NAME").stdout.strip(),
                         "INNER_NAME=<unset>")

    def test_reads_the_key_after_a_closed_backtick_block(self):
        self.assertEqual(self._run_on(self.BACKTICK_BLOCK, "AFTER_PORT").stdout.strip(),
                         "AFTER_PORT=7")


class EscapeAndCommentTest(EnvKeysCase):
    ESCAPED_NEWLINES = 'MOTD_NAME="line\\nline"\nLATER_PORT=2\n'
    COMMENT_ONLY_VALUE = "EMPTY_NAME= # it's unset\nLATER_PORT=2\n"
    JSON_IN_SINGLE_QUOTES = 'LIMITS_NAME=\'{"a": 1}\'\nLATER_PORT=2\n'

    def test_hides_a_quoted_value_that_holds_a_backslash(self):
        self.assertEqual(self._run_on(self.ESCAPED_NEWLINES, "MOTD_NAME").stdout.strip(),
                         "MOTD_NAME=<hidden>")

    def test_reads_the_key_after_a_quoted_value_that_holds_a_backslash(self):
        self.assertEqual(self._run_on(self.ESCAPED_NEWLINES, "LATER_PORT").stdout.strip(),
                         "LATER_PORT=2")

    def test_a_value_that_is_only_a_comment_is_empty(self):
        self.assertEqual(self._run_on(self.COMMENT_ONLY_VALUE, "EMPTY_NAME").stdout, "EMPTY_NAME=\n")

    def test_a_quote_inside_a_comment_does_not_stop_the_file(self):
        self.assertEqual(self._run_on(self.COMMENT_ONLY_VALUE, "LATER_PORT").stdout.strip(),
                         "LATER_PORT=2")

    def test_reads_the_key_after_json_in_single_quotes(self):
        self.assertEqual(self._run_on(self.JSON_IN_SINGLE_QUOTES, "LATER_PORT").stdout.strip(),
                         "LATER_PORT=2")


class CutUrlTest(EnvKeysCase):
    COMMENT_IN_USERINFO = f"A_URL=postgres://admin:2024 #{SECRET_VALUE}@db.internal:5432/app\n"
    QUOTED_COMMENT_IN_USERINFO = f'A_URL="postgres://admin:2024" #{SECRET_VALUE}@db.internal/app"\n'
    TAB_IN_URL = "A_URL=postgres://db.internal:54\t32/app\n"
    LONE_CARRIAGE_RETURN = "A_URL=postgres://db.internal\rPASSWORD:\t48151\nLATER_PORT=2\n"
    ARABIC_DIGITS = "A_PORT=\u0661\u0662\n"
    COLON_REDEFINITION = 'DB_HOST=localhost\nA_PEM="a\\"\nDB_HOST: other.internal\n'

    def test_hides_a_url_whose_userinfo_a_comment_cut(self):
        self.assertEqual(self._run_on(self.COMMENT_IN_USERINFO, "A_URL").stdout.strip(), "A_URL=<hidden>")

    def test_hides_a_quoted_url_whose_userinfo_a_comment_cut(self):
        self.assertEqual(self._run_on(self.QUOTED_COMMENT_IN_USERINFO, "A_URL").stdout.strip(),
                         "A_URL=<hidden>")

    def test_hides_a_url_that_holds_a_tab(self):
        self.assertEqual(self._run_on(self.TAB_IN_URL, "A_URL").stdout.strip(), "A_URL=<hidden>")

    def test_hides_a_url_on_a_line_with_a_lone_carriage_return(self):
        self.assertEqual(self._run_on(self.LONE_CARRIAGE_RETURN, "A_URL").stdout.strip(),
                         "A_URL=<hidden>")

    def test_hides_keys_after_a_lone_carriage_return(self):
        self.assertEqual(self._run_on(self.LONE_CARRIAGE_RETURN, "LATER_PORT").stdout.strip(),
                         "LATER_PORT=<hidden>")

    def test_hides_a_port_written_in_non_ascii_digits(self):
        self.assertEqual(self._run_on(self.ARABIC_DIGITS, "A_PORT").stdout.strip(), "A_PORT=<hidden>")

    def test_hides_a_key_redefined_in_colon_form_after_the_stop(self):
        self.assertEqual(self._run_on(self.COLON_REDEFINITION, "DB_HOST").stdout.strip(),
                         "DB_HOST=<hidden>")


class FileFormTest(EnvKeysCase):
    def test_reads_the_first_key_of_a_file_with_a_byte_order_mark(self):
        self.assertEqual(self._run_on("﻿PORT=8010\nDB_PORT=5432\n", "PORT").stdout, "PORT=8010\n")

    def test_drops_the_carriage_return_of_a_crlf_file(self):
        self.assertEqual(self._run_on("PORT=8010\r\nDB_PORT=5432\r\n", "PORT").stdout, "PORT=8010\n")

    def test_hides_a_key_that_follows_a_unicode_line_separator(self):
        self.assertEqual(self._run_on("FIRST_ENV=abc\u2028INNER_NAME=tail\n", "INNER_NAME").stdout.strip(),
                         "INNER_NAME=<hidden>")

    def test_an_unreadable_file_exits_one(self):
        self.assertEqual(self._run(str(self.directory / "absent.env")).returncode, UNREADABLE_EXIT)

    def test_no_arguments_exits_with_usage(self):
        self.assertEqual(self._run().returncode, USAGE_EXIT)


if __name__ == "__main__":
    unittest.main(verbosity=2)
