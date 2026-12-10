import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import sys
import uuid


ROOT = Path(__file__).resolve().parents[1]
DOCKER_COMPOSE = ("docker", "compose", "exec", "-T", "postgres")
SNAPSHOT_QUERY = (
    "SELECT "
    "(SELECT count(*) FROM api_keys), "
    "(SELECT md5(coalesce(string_agg(concat_ws(':', id, key_hash, user_id, label, tier, "
    "is_active, created_at, expires_at, revoked_at, last_used), E'\\n' ORDER BY id), '')) "
    "FROM api_keys), "
    "(SELECT string_agg(tier_name || ':' || requests_limit || ':' || window_seconds, ',' "
    "ORDER BY tier_name) FROM rate_limit_configs), "
    "(SELECT count(*) FROM rate_limit_violations), "
    "(SELECT md5(coalesce(string_agg(concat_ws(':', id, api_key_id, identifier, endpoint, "
    "violation_time, request_count, limit_exceeded, tier, ip_address, user_agent), "
    "E'\\n' ORDER BY id), '')) FROM rate_limit_violations);"
)


def run_container(arguments: list[str], **kwargs) -> subprocess.CompletedProcess:
    check = kwargs.pop("check", True)
    return subprocess.run(
        [*DOCKER_COMPOSE, *arguments],
        cwd=ROOT,
        check=check,
        **kwargs,
    )


def backup(output: Path) -> None:
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [
        *DOCKER_COMPOSE,
        "sh",
        "-c",
        'exec pg_dump --format=custom --no-owner --no-acl -U "$POSTGRES_USER" "$POSTGRES_DB"',
    ]
    try:
        with output.open("wb") as destination:
            result = subprocess.run(
                command,
                cwd=ROOT,
                stdout=destination,
                stderr=subprocess.PIPE,
                check=False,
            )
        if result.returncode:
            output.unlink(missing_ok=True)
            raise RuntimeError(
                f"pg_dump failed with exit code {result.returncode}; "
                "check database availability and permissions."
            )
    except Exception:
        output.unlink(missing_ok=True)
        raise

    try:
        output.chmod(0o600)
    except OSError:
        pass
    print(f"PostgreSQL backup created: {output}")


def query_snapshot(database: str) -> str:
    result = run_container(
        [
            "sh",
            "-c",
            'exec psql -X -A -t -F "|" -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1" -c "$2"',
            "sh",
            database,
            SNAPSHOT_QUERY,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return result.stdout.strip()


def restore_verify(backup_file: Path, require_fixtures: bool) -> None:
    backup_file = backup_file.resolve()
    if not backup_file.is_file():
        raise FileNotFoundError(f"Backup file does not exist: {backup_file}")

    result = run_container(
        ["sh", "-c", 'printf "%s" "$POSTGRES_DB"'],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    source_database = result.stdout.strip()
    if not re.fullmatch(r"[A-Za-z0-9_]+", source_database):
        raise RuntimeError("The configured PostgreSQL database name is unsupported.")

    restore_database = f"restore_check_{uuid.uuid4().hex[:12]}"
    run_container(
        [
            "sh",
            "-c",
            'exec createdb -U "$POSTGRES_USER" "$1"',
            "sh",
            restore_database,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    try:
        original = query_snapshot(source_database)
        with backup_file.open("rb") as source:
            result = run_container(
                [
                    "sh",
                    "-c",
                    'exec pg_restore --exit-on-error --no-owner --no-acl '
                    '-U "$POSTGRES_USER" -d "$1"',
                    "sh",
                    restore_database,
                ],
                stdin=source,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                check=False,
            )
        if result.returncode:
            raise RuntimeError(
                f"pg_restore failed with exit code {result.returncode}; "
                "the temporary restore database will be removed."
            )

        restored = query_snapshot(restore_database)
        if restored != original:
            raise RuntimeError(
                "Restored API-key count, tier configuration, or violation count "
                "does not match the source snapshot."
            )

        key_count, _key_fingerprint, tiers, violation_count, _violation_fingerprint = (
            original.split("|", 4)
        )
        if require_fixtures and (
            int(key_count) < 1
            or int(violation_count) < 1
            or not tiers
        ):
            raise RuntimeError(
                "Restore matched the source, but fixture API keys, tiers, and "
                "violations are required for this verification."
            )

        print(
            "Restore verified: "
            f"api_keys={key_count}, tiers={tiers}, violations={violation_count}"
        )
    finally:
        run_container(
            [
                "sh",
                "-c",
                'exec dropdb --if-exists -U "$POSTGRES_USER" "$1"',
                "sh",
                restore_database,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create and independently verify a PostgreSQL custom-format backup."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    backup_command = commands.add_parser("backup")
    default_backup = (
        Path("backups")
        / f"rate-limiter-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.dump"
    )
    backup_command.add_argument("--output", type=Path, default=default_backup)

    restore_command = commands.add_parser("restore-verify")
    restore_command.add_argument("backup_file", type=Path)
    restore_command.add_argument("--require-fixtures", action="store_true")

    arguments = parser.parse_args()
    try:
        if arguments.command == "backup":
            backup(arguments.output)
        else:
            restore_verify(arguments.backup_file, arguments.require_fixtures)
    except (OSError, subprocess.CalledProcessError, RuntimeError) as error:
        print(f"Backup operation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
